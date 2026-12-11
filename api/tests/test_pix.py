"""Seção 9: Pix. BR Code, cobrança no PSP, confirmação só pelo PSP (webhook ou
consulta), idempotência, pagamento antecipado (6.2), Pix estático com
confirmação manual, conciliação, Efí (HTTP simulado) e isolamento."""

import json
from decimal import Decimal

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Evento, Loja, Pagamento, Pedido, Sessao
from app.services import pix
from app.services.cifra import cifrar, decifrar
from app.services.pagamento.brcode import brcode_estatico, crc16, ler_campos
from app.services.pagamento.efi import EfiPixProvider
from app.services.pagamento.fake import FakePixProvider
from app.tenancy import ativar_loja
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_loja,
    criar_ponto,
    criar_produto,
    criar_usuario,
    logar,
)


@pytest.fixture
def modo_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "app_env", "dev")


async def _cenario(db: AsyncSession, client: AsyncClient, modo: str = "psp", **cfg):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    pix_cfg = {"modo": modo, "psp": "fake", "chave": "loja@exemplo.com.br", "cidade": "Goiania"}
    loja.config = {**loja.config, "taxa_servico_pct": "0", "pix": pix_cfg, **cfg}
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    refri = await criar_produto(
        db, loja, cat, "Refri", preco=Decimal("6.50"), setor_preparo="nenhum"
    )
    mesa = await criar_ponto(db, loja, "Mesa 01")
    u = await criar_usuario(db, loja, "caixa")
    h = await logar(client, loja, u)
    return loja, h, burger, refri, mesa


async def _pedido(client: AsyncClient, ponto, *itens):  # type: ignore[no-untyped-def]
    corpo = {"itens": [{"produto_id": str(p.id), "quantidade": q} for p, q in itens]}
    r = await client.post(f"/api/publico/{ponto.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    return r.json()


async def _pix(client: AsyncClient, ponto, **corpo):  # type: ignore[no-untyped-def]
    return await client.post(f"/api/publico/{ponto.qr_token}/pagamentos/pix", json=corpo)


# --- BR Code -----------------------------------------------------------------------------


def test_crc16_ccitt() -> None:
    assert crc16("123456789") == "29B1"  # valor de verificação do CRC-16/CCITT-FALSE


def test_brcode_estatico() -> None:
    codigo = brcode_estatico(
        chave="loja@exemplo.com.br",
        nome="Padaria São João",
        cidade="Goiânia",
        valor=Decimal("12.50"),
        txid="ABC123",
    )
    campos = ler_campos(codigo)
    assert campos["00"] == "01"
    assert campos["53"] == "986"
    assert campos["54"] == "12.50"
    assert campos["59"] == "PADARIA SAO JOAO"
    assert campos["60"] == "GOIANIA"
    assert "br.gov.bcb.pix" in campos["26"] and "loja@exemplo.com.br" in campos["26"]
    assert codigo[-4:] == crc16(codigo[:-4])


def test_txid_tamanho() -> None:
    t = pix.gerar_txid()
    assert 26 <= len(t) <= 35 and t.isalnum()
    assert pix.gerar_txid() != t


def test_cifra_credenciais() -> None:
    token = cifrar({"client_secret": "s3gredo"})
    assert "s3gredo" not in token
    assert decifrar(token) == {"client_secret": "s3gredo"}


# --- Fluxo com PSP -----------------------------------------------------------------------


async def test_pix_do_cliente_confirma_pelo_webhook(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, _, mesa = await _cenario(db, client)
    sessao = (await _pedido(client, mesa, (burger, "2")))["sessao"]
    r = await _pix(client, mesa)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["valor"] == "40.00" and p["status"] == "pendente"
    assert p["copia_cola"].startswith("000201") and p["qr_base64"]
    assert p["simulavel"] is False  # fora de dev, não há simulação

    # Webhook antes de pagar: consulta o PSP, nada muda.
    corpo = {"pix": [{"txid": (await db.get(Pagamento, p["id"])).txid}]}
    r = await client.post(f"/api/webhooks/pix/fake/{loja.slug}", json=corpo)
    assert r.status_code == 200
    st = await client.get(f"/api/publico/{mesa.qr_token}/pagamentos/{p['id']}")
    assert st.json()["status"] == "pendente"

    await FakePixProvider({}).simular_pagamento(corpo["pix"][0]["txid"])
    for _ in range(2):  # repetido: idempotente
        r = await client.post(f"/api/webhooks/pix/fake/{loja.slug}", json=corpo)
        assert r.status_code == 200
    st = (await client.get(f"/api/publico/{mesa.qr_token}/pagamentos/{p['id']}")).json()
    assert st["status"] == "pago" and st["copia_cola"] is None

    conta = (await client.get(f"/api/caixa/sessoes/{sessao['id']}", headers=h)).json()
    assert conta["total_pago"] == "40.00" and conta["pendente"] == "0.00"
    n = len(list(await db.scalars(select(Evento.id).where(Evento.tipo == "pix.pago"))))
    assert n == 1


async def test_navegador_nao_confirma(client: AsyncClient, db: AsyncSession) -> None:
    """Sem rota pública de confirmação; a simulação só existe em dev."""
    _, _, burger, _, mesa = await _cenario(db, client)
    await _pedido(client, mesa, (burger, "1"))
    p = (await _pix(client, mesa)).json()
    r = await client.post(f"/api/publico/{mesa.qr_token}/pagamentos/{p['id']}/simular")
    assert r.status_code == 404
    r = await client.patch(
        f"/api/publico/{mesa.qr_token}/pagamentos/{p['id']}", json={"status": "pago"}
    )
    assert r.status_code == 405
    # Webhook sem cobrança paga no PSP não confirma, por mais que diga "pago".
    pag = await db.get(Pagamento, p["id"])
    r = await client.post(
        f"/api/webhooks/pix/fake/{(await db.get(Loja, pag.loja_id)).slug}",
        json={"pix": [{"txid": pag.txid, "valor": "20.00", "status": "CONCLUIDA"}]},
    )
    await db.refresh(pag)
    assert pag.status == "pendente"


async def test_simular_em_dev(client: AsyncClient, db: AsyncSession, modo_dev: None) -> None:
    _, _, burger, _, mesa = await _cenario(db, client)
    await _pedido(client, mesa, (burger, "1"))
    p = (await _pix(client, mesa)).json()
    assert p["simulavel"] is True
    r = await client.post(f"/api/publico/{mesa.qr_token}/pagamentos/{p['id']}/simular")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "pago"
    r = await client.post(f"/api/publico/{mesa.qr_token}/pagamentos/{p['id']}/simular")
    assert r.status_code == 409


async def test_parte_da_conta_e_reuso(client: AsyncClient, db: AsyncSession) -> None:
    _, _, burger, _, mesa = await _cenario(db, client)
    await _pedido(client, mesa, (burger, "2"))
    a = (await _pix(client, mesa, valor="15.00")).json()
    b = (await _pix(client, mesa, valor="15.00")).json()
    assert a["id"] == b["id"]  # duplo toque: mesma cobrança
    c = (await _pix(client, mesa, valor="10.00")).json()
    assert c["id"] != a["id"]
    antigo = await db.get(Pagamento, a["id"])
    await db.refresh(antigo)
    assert antigo.status == "expirado"  # não deixa duas cobranças abertas
    r = await _pix(client, mesa, valor="50.00")
    assert r.status_code == 422 and r.json()["erro"] == "valor_maior_que_pendente"


async def test_pix_desligado(client: AsyncClient, db: AsyncSession) -> None:
    _, _, burger, _, mesa = await _cenario(db, client, modo="desligado")
    await _pedido(client, mesa, (burger, "1"))
    r = await _pix(client, mesa)
    assert r.status_code == 409 and r.json()["erro"] == "pix_desligado"
    info = (await client.get(f"/api/publico/{mesa.qr_token}")).json()
    assert info["loja"]["pix"] is None


async def test_sem_conta_aberta(client: AsyncClient, db: AsyncSession) -> None:
    _, _, _, _, mesa = await _cenario(db, client)
    r = await _pix(client, mesa)
    assert r.status_code == 404


# --- Pagamento antecipado (6.2) ----------------------------------------------------------


async def test_pagamento_antecipado_libera_pedido(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, refri, mesa = await _cenario(db, client, exigir_pagamento_antecipado=True)
    criado = await _pedido(client, mesa, (burger, "1"))
    pedido = criado["pedido"]
    assert pedido["status"] == "aguardando_pagamento"

    # Cozinha não vê; o caixa não fecha a conta.
    cozinha = await criar_usuario(db, loja, "cozinha", email="coz@x.com")
    hc = await logar(client, loja, cozinha)
    painel = (await client.get("/api/painel/pedidos", headers=hc)).json()
    assert all(p["id"] != pedido["id"] for p in painel["pedidos"])

    p = (await _pix(client, mesa, pedido_id=pedido["id"])).json()
    assert p["valor"] == "20.00" and p["pedido_id"] == pedido["id"]
    pag = await db.get(Pagamento, p["id"])
    await FakePixProvider({}).simular_pagamento(pag.txid)
    await client.post(f"/api/webhooks/pix/fake/{loja.slug}", json={"pix": [{"txid": pag.txid}]})

    p2 = await db.get(Pedido, pedido["id"])
    await db.refresh(p2)
    assert p2.status == "recebido"
    painel = (await client.get("/api/painel/pedidos", headers=hc)).json()
    assert any(x["id"] == pedido["id"] for x in painel["pedidos"])

    # Só bebida: vai direto para pronto depois de pago.
    so_refri = (await _pedido(client, mesa, (refri, "1")))["pedido"]
    assert so_refri["status"] == "aguardando_pagamento"
    p = (await _pix(client, mesa, pedido_id=so_refri["id"])).json()
    pag = await db.get(Pagamento, p["id"])
    await FakePixProvider({}).simular_pagamento(pag.txid)
    await pix.processar_txid(await ativar_loja(db, loja.id), loja, pag.txid)
    p3 = await db.get(Pedido, so_refri["id"])
    await db.refresh(p3)
    assert p3.status == "pronto"


async def test_antecipado_bloqueia_fechar_conta(client: AsyncClient, db: AsyncSession) -> None:
    _, h, burger, _, mesa = await _cenario(db, client, exigir_pagamento_antecipado=True)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    await client.post("/api/caixa/turnos", json={"valor_abertura": "0.00"}, headers=h)
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos",
        json={"metodo": "dinheiro", "valor": "20.00", "recebido": "20.00"},
        headers=h,
    )
    assert r.status_code == 201
    r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
    assert r.status_code == 409 and r.json()["erro"] == "pedido_aguardando"


async def test_atendente_nao_precisa_de_pix(client: AsyncClient, db: AsyncSession) -> None:
    """Pedido lançado pelo atendente não espera Pix."""
    loja, _, burger, _, mesa = await _cenario(db, client, exigir_pagamento_antecipado=True)
    at = await criar_usuario(db, loja, "atendente", email="at@x.com")
    ha = await logar(client, loja, at)
    r = await client.post(
        f"/api/atendente/pontos/{mesa.id}/pedidos",
        json={"itens": [{"produto_id": str(burger.id), "quantidade": "1"}]},
        headers={**ha, **chave()},
    )
    assert r.status_code == 201, r.text
    assert r.json()["pedido"]["status"] == "recebido"


# --- Caixa --------------------------------------------------------------------------------


async def test_caixa_pix_estatico_confirmacao_manual(client: AsyncClient, db: AsyncSession) -> None:
    _, h, burger, _, mesa = await _cenario(db, client, modo="estatico")
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos/pix", json={"valor": "20.00"}, headers=h
    )
    assert r.status_code == 409 and r.json()["erro"] == "turno_fechado"
    await client.post("/api/caixa/turnos", json={"valor_abertura": "0.00"}, headers=h)
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos/pix", json={"valor": "20.00"}, headers=h
    )
    assert r.status_code == 201, r.text
    p = r.json()["pagamento"]
    assert p["modo"] == "estatico"
    campos = ler_campos(p["copia_cola"])
    assert campos["54"] == "20.00" and "loja@exemplo.com.br" in campos["26"]

    conta = (await client.post(f"/api/caixa/pagamentos/{p['id']}/confirmar", headers=h)).json()
    assert conta["pendente"] == "0.00"
    r = await client.post(f"/api/caixa/pagamentos/{p['id']}/confirmar", headers=h)
    assert r.status_code == 409
    r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
    assert r.status_code == 200, r.text
    turno = (await client.get("/api/caixa/turnos/atual", headers=h)).json()
    por_metodo = {m["metodo"]: m["total"] for m in turno["resumo"]["por_metodo"]}
    assert por_metodo.get("pix_balcao") == "20.00"


async def test_caixa_nao_confirma_pix_do_psp(client: AsyncClient, db: AsyncSession) -> None:
    _, h, burger, _, mesa = await _cenario(db, client)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    await client.post("/api/caixa/turnos", json={"valor_abertura": "0.00"}, headers=h)
    p = (
        await client.post(
            f"/api/caixa/sessoes/{sid}/pagamentos/pix", json={"valor": "20.00"}, headers=h
        )
    ).json()["pagamento"]
    r = await client.post(f"/api/caixa/pagamentos/{p['id']}/confirmar", headers=h)
    assert r.status_code == 409 and r.json()["erro"] == "confirmacao_pelo_psp"
    pag = await db.get(Pagamento, p["id"])
    await FakePixProvider({}).simular_pagamento(pag.txid)
    conta = (await client.post(f"/api/caixa/pagamentos/{p['id']}/consultar", headers=h)).json()
    assert conta["pendente"] == "0.00"
    pix_pago = next(x for x in conta["pagamentos"] if x["id"] == p["id"])
    assert pix_pago["status"] == "pago" and pix_pago["pix"]["modo"] == "psp"


async def test_cancelar_e_fechar_cancela_pendentes(client: AsyncClient, db: AsyncSession) -> None:
    _, h, burger, _, mesa = await _cenario(db, client)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    await client.post("/api/caixa/turnos", json={"valor_abertura": "0.00"}, headers=h)
    p = (await _pix(client, mesa)).json()
    r = await client.post(f"/api/caixa/pagamentos/{p['id']}/cancelar", headers=h)
    assert r.status_code == 200
    estado = await FakePixProvider({})._estado((await db.get(Pagamento, p["id"])).txid)
    assert estado["status"] == "removida"

    p = (await _pix(client, mesa, valor="5.00")).json()
    await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos",
        json={"metodo": "credito", "valor": "20.00"},
        headers=h,
    )
    r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
    assert r.status_code == 200, r.text
    pag = await db.get(Pagamento, p["id"])
    await db.refresh(pag)
    assert pag.status == "expirado"


async def test_estorno_pix_pelo_psp(client: AsyncClient, db: AsyncSession) -> None:
    loja, _, burger, _, mesa = await _cenario(db, client)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    p = (await _pix(client, mesa)).json()
    pag = await db.get(Pagamento, p["id"])
    await FakePixProvider({}).simular_pagamento(pag.txid)
    await client.post(f"/api/webhooks/pix/fake/{loja.slug}", json={"pix": [{"txid": pag.txid}]})
    g = await criar_usuario(db, loja, "gerente", email="g@x.com")
    hg = await logar(client, loja, g)
    # Pix do cliente não depende de turno aberto.
    r = await client.post(
        f"/api/caixa/pagamentos/{p['id']}/estornar", json={"motivo": "Cliente desistiu"}, headers=hg
    )
    assert r.status_code == 200, r.text
    assert r.json()["pendente"] == "20.00"
    assert (await FakePixProvider({})._estado(pag.txid))["status"] == "devolvida"
    assert sid


# --- Conciliação --------------------------------------------------------------------------


async def test_conciliacao(client: AsyncClient, db: AsyncSession) -> None:
    loja, _, burger, _, mesa = await _cenario(db, client)
    await _pedido(client, mesa, (burger, "2"))
    pago = (await _pix(client, mesa, valor="10.00")).json()
    pag = await db.get(Pagamento, pago["id"])
    await FakePixProvider({}).simular_pagamento(pag.txid)

    from app.worker import conciliar_pix

    r = await conciliar_pix({})
    assert r["pagos"] == 1
    await db.refresh(pag)
    assert pag.status == "pago"
    assert (await conciliar_pix({}))["pagos"] == 0


async def test_conciliacao_vence_estatico(client: AsyncClient, db: AsyncSession) -> None:
    from datetime import UTC, datetime, timedelta

    loja, h, burger, _, mesa = await _cenario(db, client, modo="estatico")
    await _pedido(client, mesa, (burger, "1"))
    p = (await _pix(client, mesa)).json()
    pag = await db.get(Pagamento, p["id"])
    pag.expira_em = datetime.now(UTC) - timedelta(minutes=1)
    await db.commit()
    from app.worker import conciliar_pix

    assert (await conciliar_pix({}))["expirados"] == 1
    # Vencido ainda pode ser confirmado à mão (o cliente pagou atrasado).
    await client.post("/api/caixa/turnos", json={"valor_abertura": "0.00"}, headers=h)
    r = await client.post(f"/api/caixa/pagamentos/{p['id']}/confirmar", headers=h)
    assert r.status_code == 200
    assert r.json()["pendente"] == "0.00"


# --- Webhook ------------------------------------------------------------------------------


async def test_webhook_loja_ou_psp_errado(client: AsyncClient, db: AsyncSession) -> None:
    loja, *_ = await _cenario(db, client)
    r = await client.post("/api/webhooks/pix/fake/nao-existe", json={"pix": []})
    assert r.status_code == 404
    r = await client.post(f"/api/webhooks/pix/efi/{loja.slug}", json={"pix": []})
    assert r.status_code == 404
    r = await client.post(f"/api/webhooks/pix/fake/{loja.slug}", content=b"lixo")
    assert r.status_code == 401


async def test_isolamento_webhook_e_pix(client: AsyncClient, db: AsyncSession) -> None:
    """O webhook de uma loja não confirma Pix de outra; o cliente de uma mesa
    não vê o Pix de outra loja."""
    a, _, burger, _, mesa_a = await _cenario(db, client)
    b = await criar_loja(db, slug="outra")
    b.config = {**b.config, "pix": {"modo": "psp", "psp": "fake"}}
    await db.commit()
    mesa_b = await criar_ponto(db, b, "Mesa 01")
    await _pedido(client, mesa_a, (burger, "1"))
    p = (await _pix(client, mesa_a)).json()
    pag = await db.get(Pagamento, p["id"])
    await FakePixProvider({}).simular_pagamento(pag.txid)
    r = await client.post(f"/api/webhooks/pix/fake/{b.slug}", json={"pix": [{"txid": pag.txid}]})
    assert r.status_code == 200
    await db.refresh(pag)
    assert pag.status == "pendente"
    r = await client.get(f"/api/publico/{mesa_b.qr_token}/pagamentos/{p['id']}")
    assert r.status_code == 404
    assert a.id != b.id


# --- Admin ---------------------------------------------------------------------------------


async def test_admin_pix_cifra_e_nao_devolve_segredo(client: AsyncClient, db: AsyncSession) -> None:
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    h = await logar(client, loja, dono)
    assert (await client.get("/api/admin/pix", headers=h)).json()["modo"] == "desligado"
    r = await client.put(
        "/api/admin/pix",
        json={
            "modo": "psp",
            "psp": "efi",
            "chave": "chave@loja.com",
            "credenciais": {"client_id": "id-1", "client_secret": "segredo-1", "sandbox": True},
        },
        headers=h,
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert "segredo-1" not in json.dumps(corpo)
    assert corpo["credenciais"]["client_secret"] is True
    assert corpo["credenciais"]["certificado"] is False
    assert corpo["url_webhook"].endswith(f"/api/webhooks/pix/efi/{loja.slug}")
    await db.refresh(loja)
    assert "segredo-1" not in json.dumps(loja.config)
    cred = decifrar(loja.config["pix"]["credenciais"])
    assert cred["client_secret"] == "segredo-1" and cred["webhook_hmac"]

    # Salvar de novo sem o segredo mantém o gravado.
    r = await client.put(
        "/api/admin/pix",
        json={"modo": "psp", "psp": "efi", "chave": "chave@loja.com", "credenciais": {}},
        headers=h,
    )
    await db.refresh(loja)
    novo = decifrar(loja.config["pix"]["credenciais"])
    assert novo["client_secret"] == "segredo-1" and novo["webhook_hmac"] == cred["webhook_hmac"]

    caixa = await criar_usuario(db, loja, "caixa", email="cx@x.com")
    hc = await logar(client, loja, caixa)
    assert (await client.get("/api/admin/pix", headers=hc)).status_code == 403


async def test_admin_testar_estatico(client: AsyncClient, db: AsyncSession) -> None:
    loja = await criar_loja(db)
    h = await logar(client, loja, await criar_usuario(db, loja, "dono"))
    r = await client.post("/api/admin/pix/testar", headers=h)
    assert r.status_code == 409
    await client.put(
        "/api/admin/pix",
        json={"modo": "estatico", "chave": "+5562999990000", "cidade": "Goiania"},
        headers=h,
    )
    r = (await client.post("/api/admin/pix/testar", headers=h)).json()
    assert r["ok"] and ler_campos(r["copia_cola"])["54"] == "0.01"


async def test_admin_config(client: AsyncClient, db: AsyncSession) -> None:
    loja = await criar_loja(db)
    h = await logar(client, loja, await criar_usuario(db, loja, "gerente"))
    cfg = (await client.get("/api/admin/config", headers=h)).json()
    assert cfg["taxa_servico_pct"] == "10.00"
    cfg.pop("pix_ativo")
    cfg.update(
        exigir_confirmacao_primeiro_pedido=True,
        mensagem_boas_vindas="Bem-vindo!",
        horario_funcionamento={"inicio": "06:00", "fim": "22:00"},
    )
    r = await client.put("/api/admin/config", json=cfg, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["exigir_confirmacao_primeiro_pedido"] is True
    cfg["cozinha_alerta_vermelho_min"] = 1
    r = await client.put("/api/admin/config", json=cfg, headers=h)
    assert r.status_code == 422


# --- Efí (HTTP simulado) -----------------------------------------------------------------


class _EfiFalsa:
    def __init__(self) -> None:
        self.cobs: dict[str, dict] = {}
        self.chamadas: list[str] = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.chamadas.append(f"{req.method} {req.url.path}")
        if req.url.path == "/oauth/token":
            if (
                req.headers["authorization"]
                != "Basic " + __import__("base64").b64encode(b"cid:csecret").decode()
            ):
                return httpx.Response(401, json={"error": "invalid_client"})
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        assert req.headers["authorization"] == "Bearer tok"
        partes = req.url.path.split("/")
        if req.method == "PUT" and partes[2] == "cob":
            corpo = json.loads(req.content)
            txid = partes[3]
            self.cobs[txid] = {"txid": txid, "status": "ATIVA", "valor": corpo["valor"]}
            return httpx.Response(
                201, json={**self.cobs[txid], "pixCopiaECola": "00020101021226...6304ABCD"}
            )
        if req.method == "GET" and partes[2] == "cob":
            return httpx.Response(200, json=self.cobs[partes[3]])
        if req.method == "PATCH" and partes[2] == "cob":
            self.cobs[partes[3]]["status"] = "REMOVIDA_PELO_USUARIO_RECEBEDOR"
            return httpx.Response(200, json=self.cobs[partes[3]])
        if req.method == "PUT" and partes[2] == "pix":
            return httpx.Response(201, json={"status": "EM_PROCESSAMENTO"})
        if req.method == "PUT" and partes[2] == "webhook":
            return httpx.Response(204)
        return httpx.Response(404, json={"mensagem": "rota desconhecida"})

    def pagar(self, txid: str) -> None:
        c = self.cobs[txid]
        c["status"] = "CONCLUIDA"
        c["pix"] = [
            {
                "endToEndId": "E123",
                "txid": txid,
                "valor": c["valor"]["original"],
                "horario": "2026-12-09T15:00:00.000Z",
            }
        ]


async def test_efi_fluxo_completo(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    efi = _EfiFalsa()
    monkeypatch.setitem(
        pix.PROVEDORES, "efi", lambda c: EfiPixProvider(c, transport=httpx.MockTransport(efi))
    )
    loja, _, burger, _, mesa = await _cenario(db, client)
    dono = await criar_usuario(db, loja, "dono", email="d@x.com")
    hd = await logar(client, loja, dono)
    r = await client.put(
        "/api/admin/pix",
        json={
            "modo": "psp",
            "psp": "efi",
            "chave": "chave@loja.com",
            "credenciais": {"client_id": "cid", "client_secret": "csecret"},
        },
        headers=hd,
    )
    assert r.status_code == 200
    t = (await client.post("/api/admin/pix/testar", headers=hd)).json()
    assert t["ok"], t
    assert any(c.startswith("PUT /v2/webhook/") for c in efi.chamadas)

    await _pedido(client, mesa, (burger, "1"))
    p = (await _pix(client, mesa)).json()
    assert p["copia_cola"].startswith("000201")
    pag = await db.get(Pagamento, p["id"])
    assert efi.cobs[pag.txid]["valor"] == {"original": "20.00"}

    await db.refresh(loja)
    hmac = decifrar(loja.config["pix"]["credenciais"])["webhook_hmac"]
    url = f"/api/webhooks/pix/efi/{loja.slug}"
    r = await client.post(f"{url}?hmac=errado", json={"pix": [{"txid": pag.txid}]})
    assert r.status_code == 401
    efi.pagar(pag.txid)
    r = await client.post(f"{url}/pix?hmac={hmac}&ignorar=", json={"pix": [{"txid": pag.txid}]})
    assert r.status_code == 200, r.text
    await db.refresh(pag)
    assert pag.status == "pago"
    assert pag.payload_webhook["status"] == "CONCLUIDA"


async def test_efi_credencial_errada(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    efi = _EfiFalsa()
    monkeypatch.setitem(
        pix.PROVEDORES, "efi", lambda c: EfiPixProvider(c, transport=httpx.MockTransport(efi))
    )
    loja = await criar_loja(db)
    h = await logar(client, loja, await criar_usuario(db, loja, "dono"))
    await client.put(
        "/api/admin/pix",
        json={
            "modo": "psp",
            "psp": "efi",
            "chave": "c@l.com",
            "credenciais": {"client_id": "x", "client_secret": "y"},
        },
        headers=h,
    )
    r = (await client.post("/api/admin/pix/testar", headers=h)).json()
    assert r["ok"] is False and "recusou" in r["mensagem"]


async def test_pix_pago_que_fecha_a_conta_continua_legivel(
    client: AsyncClient, db: AsyncSession
) -> None:
    """Fechamento automático: o Pix que completa a conta (já entregue) fecha a
    sessão, e o celular ainda precisa ler o "pago". Outra mesa não lê."""
    loja, _, _, refri, mesa = await _cenario(db, client)
    outra = await criar_ponto(db, loja, "Mesa 02")
    cozinha = await logar(client, loja, await criar_usuario(db, loja, "gerente"))
    ped = await _pedido(client, mesa, (refri, "1"))  # sem preparo: já nasce pronto
    r = await client.patch(
        f"/api/painel/pedidos/{ped['pedido']['id']}", json={"status": "entregue"}, headers=cozinha
    )
    assert r.status_code == 200, r.text
    p = (await _pix(client, mesa)).json()
    txid = (await db.get(Pagamento, p["id"])).txid
    await FakePixProvider({}).simular_pagamento(txid)
    r = await client.post(f"/api/webhooks/pix/fake/{loja.slug}", json={"pix": [{"txid": txid}]})
    assert r.status_code == 200

    s = await db.get(Sessao, ped["sessao"]["id"], populate_existing=True)
    assert s is not None and s.status == "fechada"
    st = await client.get(f"/api/publico/{mesa.qr_token}/pagamentos/{p['id']}")
    assert st.status_code == 200 and st.json()["status"] == "pago"
    r = await client.get(f"/api/publico/{outra.qr_token}/pagamentos/{p['id']}")
    assert r.status_code == 404
