"""Sobe a API de verdade (uvicorn num processo separado) e percorre o fluxo novo por HTTP.

Os outros testes chamam o app dentro do mesmo processo. Este pega erros que só
aparecem com o servidor rodando: importação, startup, middlewares, cookies e
serialização na rede. Usa o mesmo banco e o mesmo Redis de teste.
"""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Pagamento
from app.services import dois_fatores
from app.services.pagamento.cartao import FakeCartaoProvider
from app.worker import emitir_nfce
from tests.conftest import API_DIR
from tests.fabrica import (
    SENHA,
    chave,
    criar_categoria,
    criar_loja,
    criar_ponto,
    criar_produto,
    criar_usuario,
    logar,
)
from tests.util_melhorias import abrir_turno, conta, pedir


def _porta_livre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def servidor() -> Iterator[str]:
    porta = _porta_livre()
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(porta),
        ],
        cwd=API_DIR,
        env=dict(os.environ),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    base = f"http://127.0.0.1:{porta}"
    try:
        limite = time.monotonic() + 30
        while True:
            if proc.poll() is not None:
                saida = proc.stdout.read().decode() if proc.stdout else ""
                pytest.fail(f"a API não subiu:\n{saida}")
            try:
                if httpx.get(f"{base}/api/health", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > limite:
                pytest.fail("a API não respondeu em 30 s")
            time.sleep(0.2)
        yield base
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


async def test_api_de_verdade_conta_com_cupom_maquininha_nfce_avaliacao_e_tv(
    servidor: str, db: AsyncSession
) -> None:
    loja = await criar_loja(db)
    loja.config = {
        **loja.config,
        "fiscal": {"ativo": True, "provedor": "fake", "ambiente": "homologacao", "serie": 1},
    }
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    refri = await criar_produto(
        db, loja, cat, "Refri", preco=Decimal("6.00"), setor_preparo="nenhum"
    )
    mesa = await criar_ponto(db, loja, "Mesa 01")
    gerente = await criar_usuario(db, loja, "gerente")

    async with httpx.AsyncClient(base_url=servidor, timeout=10) as c:
        r = await c.get("/api/health")
        assert r.json()["checks"] == {"banco": "ok", "redis": "ok"}
        caminhos = (await c.get("/api/openapi.json")).json()["paths"]
        for novo in (
            "/api/admin/tef",
            "/api/tef/agente/proxima",
            "/api/admin/cupons",
            "/api/admin/rede",
            "/api/admin/ifood",
            "/api/publico/senhas/{token}",
        ):
            assert novo in caminhos, novo

        h = await logar(c, loja, gerente)

        # Painel de senhas na TV.
        await c.put("/api/admin/senhas", json={"ativo": True, "tipos": ["mesa"]}, headers=h)
        link = (await c.get("/api/admin/senhas", headers=h)).json()["link"]
        tv = await c.get(f"/api/publico/senhas/{link.rsplit('/', 1)[1]}")
        assert tv.status_code == 200 and tv.json()["prontos"] == []

        # Cupom de 10% aplicado pelo caixa.
        r = await c.post(
            "/api/admin/cupons",
            json={"codigo": "DEZ", "tipo": "percentual", "valor": "10.00"},
            headers=h,
        )
        assert r.status_code == 201, r.text
        sid = (await pedir(c, mesa, (burger, "1"), (refri, "1")))["sessao"]["id"]
        await abrir_turno(c, h)
        r = await c.post(f"/api/caixa/sessoes/{sid}/cupom", json={"codigo": "dez"}, headers=h)
        assert r.status_code == 200, r.text
        cc = await conta(c, h, sid)
        assert cc["cupom_codigo"] == "DEZ" and cc["cupom_desconto"] == "2.60"
        total = cc["total"]
        assert Decimal(total) == Decimal(cc["subtotal"]) + Decimal(cc["taxa_servico"]) - Decimal(
            "2.60"
        )

        # Maquininha pelo programa local (agente), cada lado só por HTTP.
        await c.put("/api/admin/tef", json={"modo": "agente"}, headers=h)
        token = (await c.post("/api/admin/tef/token", headers=h)).json()["token"]
        ag = {"Authorization": f"Bearer {token}"}
        r = await c.post(
            f"/api/caixa/sessoes/{sid}/tef", json={"metodo": "debito", "valor": total}, headers=h
        )
        assert r.status_code == 201, r.text
        tx = (await c.get("/api/tef/agente/proxima", headers=ag)).json()["transacao"]
        assert tx["valor"] == total
        r = await c.post(
            f"/api/tef/agente/{tx['id']}/resultado",
            json={"aprovada": True, "nsu": "123456", "bandeira": "VISA"},
            headers=ag,
        )
        assert r.status_code == 200, r.text
        assert (await c.get(f"/api/caixa/tef/{tx['id']}", headers=h)).json()["status"] == "aprovada"
        assert (await conta(c, h, sid))["pendente"] == "0.00"

        # Fecha a conta: a NFC-e nasce pendente e o worker emite.
        r = await c.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
        assert r.status_code == 200, r.text
        assert await emitir_nfce({}) == 1
        assert (await conta(c, h, sid))["nfce"]["status"] == "autorizada"

        # O cliente avalia pelo mesmo QR.
        r = await c.post(
            f"/api/publico/{mesa.qr_token}/avaliacao",
            json={"sessao_id": sid, "nota": 5, "comentario": "Rápido"},
        )
        assert r.status_code == 201, r.text
        resumo = (await c.get("/api/admin/avaliacoes", headers=h)).json()["resumo"]
        assert resumo["total"] == 1 and resumo["media"] == 5


async def test_api_de_verdade_reserva_duas_etapas_compra_idioma_e_cartao(
    servidor: str, db: AsyncSession
) -> None:
    loja = await criar_loja(db)
    loja.config = {**loja.config, "taxa_servico_pct": "0"}
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    mesa = await criar_ponto(db, loja, "Mesa 07")
    dono = await criar_usuario(db, loja, "dono")

    async with httpx.AsyncClient(base_url=servidor, timeout=10) as c:
        caminhos = (await c.get("/api/openapi.json")).json()["paths"]
        for novo in (
            "/api/publico/lojas/{slug}/reservas",
            "/api/atendente/garcons",
            "/api/caixa/entregas/acerto",
            "/api/admin/fidelidade/aniversario",
            "/api/admin/traducoes",
            "/api/auth/login/2fa",
            "/api/admin/contas-pagar",
            "/api/admin/estoque/sugestao-compra",
        ):
            assert novo in caminhos, novo

        h = await logar(c, loja, dono)

        # Login em duas etapas: liga, e a senha sozinha não entra mais.
        segredo = (await c.post("/api/auth/2fa/iniciar", headers=h)).json()["segredo"]
        agora = dois_fatores.codigo(segredo, dois_fatores.passo_atual(time.time()))
        r = await c.post("/api/auth/2fa/ativar", json={"codigo": agora}, headers=h)
        assert r.status_code == 200, r.text
        recuperacao = r.json()["codigos_recuperacao"][0]
        corpo = {"email": dono.email, "senha": SENHA, "loja": loja.slug}
        r = await c.post("/api/auth/login", json=corpo)
        assert r.json()["precisa_2fa"] is True and "access_token" not in r.json()
        r = await c.post(
            "/api/auth/login/2fa", json={"desafio": r.json()["desafio"], "codigo": recuperacao}
        )
        assert r.status_code == 200, r.text
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}

        # Reserva pelo link: a mesa aparece reservada para a equipe.
        r = await c.put(
            "/api/admin/reservas/config",
            json={"ativo": True, "confirmacao": "automatica", "aviso_min": 60},
            headers=h,
        )
        assert r.status_code == 200, r.text
        r = await c.post(
            "/api/atendente/reservas",
            json={
                "nome": "Ana Souza",
                "telefone": "62999991234",
                "pessoas": 2,
                "inicio": (datetime.now(UTC) + timedelta(minutes=40)).isoformat(),
                "ponto_id": str(mesa.id),
            },
            headers=h,
        )
        assert r.status_code == 201, r.text
        mesas = (await c.get("/api/atendente/mesas", headers=h)).json()
        assert mesas[0]["situacao"] == "reservada" and mesas[0]["reserva"]["nome"] == "Ana Souza"

        # Compra com fornecedor vira conta a pagar e entra no estoque.
        fid = (
            await c.post("/api/admin/fornecedores", json={"nome": "Atacado Bom"}, headers=h)
        ).json()["id"]
        iid = (await c.post("/api/admin/estoque/insumos", json={"nome": "Pão"}, headers=h)).json()[
            "id"
        ]
        r = await c.post(
            "/api/admin/compras",
            json={
                "fornecedor_id": fid,
                "itens": [{"insumo_id": iid, "quantidade": "50", "custo": "40.00"}],
                "pago": False,
            },
            headers=h,
        )
        assert r.status_code == 201, r.text
        assert r.json()["conta"]["valor"] == "40.00"
        totais = (await c.get("/api/admin/contas-pagar", headers=h)).json()["totais"]
        assert totais["em_aberto"] == "40.00"

        # Cardápio em inglês para o cliente.
        await c.put("/api/admin/idiomas", json={"ativos": ["en"]}, headers=h)
        r = await c.put(
            "/api/admin/traducoes",
            json={
                "itens": [{"tipo": "produto", "id": str(burger.id), "en": {"nome": "Burger EN"}}]
            },
            headers=h,
        )
        assert r.status_code == 200, r.text
        cardapio = (await c.get(f"/api/publico/{mesa.qr_token}/cardapio?idioma=en")).json()
        assert "Burger EN" in str(cardapio)

        # Pedido online pago com cartão (provedor de teste), confirmado pelo webhook.
        await c.put("/api/admin/cartao", json={"ativo": True, "psp": "fake"}, headers=h)
        r = await c.put(
            "/api/admin/online",
            json={
                "ativo": True,
                "retirada": True,
                "entrega": False,
                "bairros": [],
                "pedido_minimo": "0",
                "pagamento": "pix",
                "cartao": True,
            },
            headers=h,
        )
        assert r.status_code == 200, r.text
        token = (await c.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
        r = await c.post(
            f"/api/publico/{token}/pedidos",
            json={
                "itens": [{"produto_id": str(burger.id), "quantidade": "1"}],
                "entrega": {"modalidade": "retirada", "nome": "Ana", "telefone": "62999991234"},
            },
            headers=chave(),
        )
        assert r.status_code == 201, r.text
        hs = {"X-Sessao": r.json()["sessao_token"]}
        r = await c.post(
            f"/api/publico/{token}/pagamentos/cartao",
            json={"pedido_id": r.json()["pedido"]["id"]},
            headers=hs,
        )
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        ref = (await db.get(Pagamento, pid)).txid
        await FakeCartaoProvider().simular(ref)
        r = await c.post(f"/api/webhooks/cartao/fake/{loja.slug}", json={"referencias": [ref]})
        assert r.status_code == 200, r.text
        r = await c.get(f"/api/publico/{token}/pagamentos/{pid}", headers=hs)
        assert r.json()["status"] == "pago"


async def test_api_de_verdade_fila_vale_balanca_etiqueta_rastreio_e_apps(
    servidor: str, db: AsyncSession
) -> None:
    loja = await criar_loja(db)
    loja.config = {
        **loja.config,
        "taxa_servico_pct": "0",
        "pix": {"modo": "psp", "psp": "fake"},
        "whatsapp": {"provedor": "fake"},
    }
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"), codigo="BRG")
    mesa = await criar_ponto(db, loja, "Mesa 07")
    dono = await criar_usuario(db, loja, "dono")

    async with httpx.AsyncClient(base_url=servidor, timeout=10) as c:
        caminhos = (await c.get("/api/openapi.json")).json()["paths"]
        for novo in (
            "/api/publico/lojas/{slug}/fila",
            "/api/atendente/fila/{fila_id}",
            "/api/atendente/balanca",
            "/api/impressao/balanca",
            "/api/painel/etiquetas",
            "/api/impressao/etiquetas",
            "/api/admin/estoque/validades",
            "/api/publico/lojas/{slug}/vales",
            "/api/caixa/sessoes/{sessao_id}/vale",
            "/api/admin/telegram",
            "/api/publico/rastreio/{token}",
            "/api/publico/entregador/{token}/posicao",
            "/api/admin/delivery/{app}/simular",
        ):
            assert novo in caminhos, novo
        h = await logar(c, loja, dono)

        # Lista de espera: entra pelo QR e é chamado para a mesa.
        await c.put("/api/admin/fila/config", json={"ativo": True}, headers=h)
        r = await c.post(
            f"/api/publico/lojas/{loja.slug}/fila",
            json={"nome": "Ana", "telefone": "62999991234", "pessoas": 2},
        )
        assert r.status_code == 201, r.text
        token_fila = r.json()["token"]
        r = await c.patch(
            f"/api/atendente/fila/{r.json()['id']}",
            json={"status": "chamado", "ponto_id": str(mesa.id)},
            headers=h,
        )
        assert r.status_code == 200, r.text
        r = await c.get(f"/api/publico/fila/{token_fila}")
        assert r.json()["mesa"] == "Mesa 07"

        # Alérgeno no cardápio.
        r = await c.patch(
            f"/api/admin/produtos/{burger.id}", json={"alergenos": ["gluten"]}, headers=h
        )
        assert r.status_code == 200, r.text
        cardapio = (await c.get(f"/api/publico/{mesa.qr_token}/cardapio")).json()
        assert cardapio["categorias"][0]["produtos"][0]["alergenos"] == ["gluten"]

        # Balança e etiqueta pelo agente local.
        imp = (await c.post("/api/admin/impressoras", json={"nome": "Cozinha"}, headers=h)).json()
        ha = {"Authorization": f"Bearer {imp['token']}"}
        await c.post("/api/impressao/balanca", json={"peso_kg": "0.512"}, headers=ha)
        assert (await c.get("/api/atendente/balanca", headers=h)).json()["peso_kg"] == "0.512"
        await c.post(
            "/api/painel/etiquetas", json={"nome": "Molho", "validade_horas": 48}, headers=h
        )
        assert len((await c.get("/api/impressao/etiquetas", headers=ha)).json()["etiquetas"]) == 1

        # Vale-presente vendido no balcão paga a conta da mesa.
        await c.put("/api/admin/vales/config", json={"ativo": True}, headers=h)
        await c.post("/api/caixa/turnos", json={"valor_abertura": "50.00"}, headers=h)
        vale = (
            await c.post(
                "/api/admin/vales",
                json={"valor": "30.00", "forma_pagamento": "dinheiro", "comprador_nome": "Rui"},
                headers=h,
            )
        ).json()
        p = await pedir(c, mesa, (burger, 1))
        r = await c.post(
            f"/api/caixa/sessoes/{p['sessao']['id']}/vale",
            json={"codigo": vale["codigo"]},
            headers=h,
        )
        assert r.status_code == 201, r.text
        assert r.json()["saldo_restante"] == "10.00"

        # Telegram de teste responde o dono.
        await c.put(
            "/api/admin/telegram", json={"provedor": "fake", "autorizados": [77]}, headers=h
        )
        r = await c.post(
            "/api/admin/telegram/simular", json={"chat_id": 77, "texto": "/caixa"}, headers=h
        )
        assert "caixa(s) aberto(s)" in r.json()["resposta"]

        # App de delivery de teste: o pedido entra na rodada do worker.
        r = await c.put("/api/admin/delivery/rappi", json={"provedor": "fake"}, headers=h)
        assert r.status_code == 200, r.text
        r = await c.post("/api/admin/delivery/rappi/simular", json={}, headers=h)
        assert r.status_code == 201, r.text


async def test_api_de_verdade_margem_xml_cartoes_rodizio_indicacao_e_ponto(
    servidor: str, db: AsyncSession
) -> None:
    from app.models import FichaTecnica, Insumo
    from tests.test_nfe_compra import nota

    loja = await criar_loja(db)
    loja.config = {**loja.config, "taxa_servico_pct": "10", "couvert_valor": "5.00"}
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    mesa = await criar_ponto(db, loja, "Mesa 09")
    dono = await criar_usuario(db, loja, "dono")
    cozinha = await criar_usuario(db, loja, "cozinha", email="coz-real@x.com")
    carne = Insumo(loja_id=loja.id, nome="Carne", unidade="kg", saldo=Decimal("10"))
    db.add(carne)
    await db.flush()
    db.add(
        FichaTecnica(
            loja_id=loja.id, produto_id=burger.id, insumo_id=carne.id, quantidade=Decimal("0.2")
        )
    )
    await db.commit()

    async with httpx.AsyncClient(base_url=servidor, timeout=10) as c:
        caminhos = (await c.get("/api/openapi.json")).json()["paths"]
        for novo in (
            "/api/admin/margem",
            "/api/admin/compras/xml/previa",
            "/api/admin/compras/xml",
            "/api/admin/conferencia",
            "/api/admin/conferencia/repasses/csv",
            "/api/caixa/sessoes/{sessao_id}/couvert",
            "/api/admin/rodizios",
            "/api/atendente/pontos/{ponto_id}/rodizio",
            "/api/admin/previsao",
            "/api/ponto",
            "/api/admin/ponto",
        ):
            assert novo in caminhos, novo
        h = await logar(c, loja, dono)

        # XML da nota: a carne entra com custo e vira conta a pagar.
        previa = (
            await c.post("/api/admin/compras/xml/previa", json={"xml": nota()}, headers=h)
        ).json()
        assert {i["codigo"]: i["insumo_id"] for i in previa["itens"]}["CARNE"] == str(carne.id)
        r = await c.post(
            "/api/admin/compras/xml",
            json={"xml": nota(), "itens": [{"numero": 2, "insumo_id": str(carne.id)}]},
            headers=h,
        )
        assert r.status_code == 201, r.text

        # Rodízio com couvert na mesa; burger sai a R$ 0.
        r = await c.post(
            "/api/admin/rodizios",
            json={"nome": "Burger livre", "preco_adulto": "50", "categorias": [str(cat.id)]},
            headers=h,
        )
        rod = r.json()
        r = await c.post(
            f"/api/atendente/pontos/{mesa.id}/rodizio",
            json={"rodizio_id": rod["id"], "adultos": 2},
            headers=h,
        )
        assert r.status_code == 200, r.text
        sid = r.json()["id"]
        p = await pedir(c, mesa, (burger, 4))
        assert p["pedido"]["total"] == "0.00"
        # 100 de rodízio + 10 de taxa + 2 × 5 de couvert.
        assert p["sessao"]["total"] == "120.00" and p["sessao"]["couvert"] == "10.00"
        await abrir_turno(c, h)
        r = await c.post(
            f"/api/caixa/sessoes/{sid}/pagamentos",
            json={"metodo": "credito", "valor": "120.00"},
            headers=h,
        )
        assert r.status_code == 201, r.text
        if (await conta(c, h, sid))["status"] != "fechada":
            r = await c.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
            assert r.status_code == 200, r.text

        margem = (await c.get("/api/admin/margem", headers=h)).json()
        assert margem["totais"]["receita_rodizio"] == "100.00"
        hoje = datetime.now(UTC).date()
        q = {"de": str(hoje - timedelta(days=2)), "ate": str(hoje + timedelta(days=40))}
        conf = (await c.get("/api/admin/conferencia", params=q, headers=h)).json()
        assert conf["totais"][0]["bruto"] == "120.00"
        assert (await c.get("/api/admin/previsao", headers=h)).status_code == 200

        # Ponto de quem é da cozinha.
        hc = await logar(c, loja, cozinha)
        r = await c.post("/api/ponto", json={"tipo": "entrada"}, headers=hc)
        assert r.status_code == 201, r.text
        rel = (await c.get("/api/admin/ponto", headers=h)).json()
        assert rel["registros"][0]["usuario"] == cozinha.nome


async def test_worker_de_verdade_passa_das_tarefas_periodicas(db: AsyncSession) -> None:
    """Sobe o worker ARQ num processo separado e espera as tarefas periódicas
    novas rodarem de verdade (apps de delivery, Telegram, fila, vales). Pega erro
    de importação ou de nome que só aparece quando a tarefa roda no horário."""
    import asyncio

    from sqlalchemy import select

    from app.models import PedidoApp
    from app.services.mensageria.delivery import fake_novo_pedido
    from app.services.mensageria.telegram import fake_mensagem, fake_respostas

    loja = await criar_loja(db)
    loja.config = {
        **loja.config,
        "delivery_apps": {"aiqfome": {"provedor": "fake", "confirmar_auto": True}},
        "telegram": {"provedor": "fake", "autorizados": [42]},
        "fila_espera": {"ativo": True},
        "pix": {"modo": "psp", "psp": "fake"},
    }
    await db.commit()
    await fake_novo_pedido(
        "aiqfome",
        loja.id,
        {
            "id": "AQ-1",
            "display_id": "1",
            "delivery_type": "pickup",
            "items": [{"name": "Pão", "quantity": 1, "unit_price": 5, "total": 5}],
            "total": 5,
        },
    )
    await fake_mensagem(loja.id, 42, "/vendas")

    async def efeitos() -> tuple[bool, bool]:
        pedido = await db.scalar(select(PedidoApp).where(PedidoApp.loja_id == loja.id))
        await db.commit()
        return pedido is not None, bool(await fake_respostas(loja.id))

    proc = subprocess.Popen(
        [sys.executable, "-m", "arq", "app.worker.WorkerSettings"],
        cwd=API_DIR,
        env=dict(os.environ),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        limite = time.monotonic() + 75
        pronto = (False, False)
        while time.monotonic() < limite and proc.poll() is None:
            pronto = await efeitos()
            if all(pronto):
                break
            await asyncio.sleep(2)
        # Mais uma volta das tarefas de poucos segundos depois do primeiro efeito.
        await asyncio.sleep(6)
        vivo = proc.poll() is None
    finally:
        proc.terminate()
        try:
            saida = proc.communicate(timeout=15)[0].decode()
        except subprocess.TimeoutExpired:
            proc.kill()
            saida = proc.communicate()[0].decode()
    assert vivo, f"o worker caiu:\n{saida}"
    assert all(pronto), f"tarefas periódicas não rodaram {pronto}:\n{saida}"
    assert "Traceback" not in saida, saida
    assert "_falhou" not in saida, saida
