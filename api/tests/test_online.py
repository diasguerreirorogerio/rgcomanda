"""Pedido online: retirada e entrega. Taxa de entrega sempre do servidor, pedido
mínimo, bairros atendidos, Pix com a taxa, aceite quando paga na entrega, link
`/p/<slug>`, painel/atendente e LGPD."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Pagamento, Pedido, PontoAtendimento, Sessao
from app.services.pagamento.fake import FakePixProvider
from app.services.sessao import expirar_sessoes_inativas
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_loja,
    criar_produto,
    criar_usuario,
    dono_logado,
    logar,
)

ONLINE = {
    "ativo": True,
    "retirada": True,
    "entrega": True,
    "bairros": [{"nome": "Centro", "taxa": "5.00"}, {"nome": "Setor Bueno", "taxa": "8.50"}],
    "pedido_minimo": "15.00",
    "tempo_retirada_min": 20,
    "tempo_entrega_min": 45,
    "pagamento": "na_entrega",
}

RETIRADA = {"modalidade": "retirada", "nome": "Ana Souza", "telefone": "(62) 99999-1234"}
ENTREGA = {
    "modalidade": "entrega",
    "nome": "Bruno Lima",
    "telefone": "62988887777",
    "endereco": "Rua 10, 123",
    "complemento": "Apto 4",
    "bairro": "setor  bueno",
    "referencia": "Perto da praça",
}


async def _cenario(client: AsyncClient, db: AsyncSession, **online):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    loja.config = {
        **loja.config,
        "taxa_servico_pct": "10",
        "pix": {"modo": "psp", "psp": "fake", "chave": "loja@x.com", "cidade": "Goiania"},
    }
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    r = await client.put("/api/admin/online", json={**ONLINE, **online}, headers=h)
    assert r.status_code == 200, r.text
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
    return loja, h, burger, token


async def _pedir(client: AsyncClient, token: str, produto, entrega, qtd="1"):  # type: ignore[no-untyped-def]
    corpo = {"itens": [{"produto_id": str(produto.id), "quantidade": qtd}], "entrega": entrega}
    return await client.post(f"/api/publico/{token}/pedidos", json=corpo, headers=chave())


async def test_config_e_link(client: AsyncClient, db: AsyncSession) -> None:
    loja, h = await dono_logado(client, db)
    r = await client.get(f"/api/publico/lojas/{loja.slug}/online")
    assert r.status_code == 404

    r = await client.put("/api/admin/online", json={**ONLINE, "bairros": []}, headers=h)
    assert r.json()["erro"] == "sem_bairros"
    r = await client.put(
        "/api/admin/online", json={**ONLINE, "retirada": False, "entrega": False}, headers=h
    )
    assert r.json()["erro"] == "sem_modalidade"
    dup = [{"nome": "Centro", "taxa": "1"}, {"nome": "centro", "taxa": "2"}]
    r = await client.put("/api/admin/online", json={**ONLINE, "bairros": dup}, headers=h)
    assert r.status_code == 422

    r = await client.put("/api/admin/online", json=ONLINE, headers=h)
    assert r.status_code == 200
    assert r.json()["link"].endswith(f"/p/{loja.slug}")
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
    info = (await client.get(f"/api/publico/{token}")).json()
    assert info["ponto"]["tipo"] == "online" and info["sessao"] is None
    assert info["loja"]["online"]["bairros"][1] == {"nome": "Setor Bueno", "taxa": "8.50"}

    # O ponto online não aparece na lista de mesas/QR do admin.
    pontos = (await client.get("/api/admin/pontos", headers=h)).json()
    assert all(p["tipo"] != "online" for p in pontos)

    # Desligar: o link some e o token deixa de funcionar.
    await client.put("/api/admin/online", json={**ONLINE, "ativo": False}, headers=h)
    assert (await client.get(f"/api/publico/lojas/{loja.slug}/online")).status_code == 404
    assert (await client.get(f"/api/publico/{token}")).status_code == 404
    # Religar reaproveita o mesmo ponto.
    await client.put("/api/admin/online", json=ONLINE, headers=h)
    r = await client.get(f"/api/publico/lojas/{loja.slug}/online")
    assert r.json()["qr_token"] == token
    n = await db.scalar(
        select(PontoAtendimento.id).where(
            PontoAtendimento.loja_id == loja.id, PontoAtendimento.tipo == "online"
        )
    )
    assert n is not None


async def test_retirada_aguarda_aceite_sem_taxa(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, token = await _cenario(client, db)
    r = await _pedir(client, token, burger, RETIRADA)
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["pedido"]["status"] == "aguardando_confirmacao"
    s = corpo["sessao"]
    # Sem taxa de serviço (não é mesa) e sem taxa de entrega na retirada.
    assert s["total"] == "20.00" and s["taxa_entrega"] == "0.00"
    assert s["entrega"]["telefone"] == "62999991234"
    assert corpo["sessao_token"]
    pedido = await db.get(Pedido, corpo["pedido"]["id"])
    assert pedido.origem == "online"

    # Chamado de garçom não existe no pedido online.
    r = await client.post(
        f"/api/publico/{token}/chamados",
        json={"tipo": "garcom"},
        headers={"X-Sessao": corpo["sessao_token"]},
    )
    assert r.json()["erro"] == "chamado_indisponivel"

    # O atendente vê o pedido com os dados de contato.
    at = await criar_usuario(db, loja, "atendente", email="at@x.com")
    ha = await logar(client, loja, at)
    mesas = (await client.get("/api/atendente/mesas", headers=ha)).json()
    online = next(m for m in mesas if m["tipo"] == "online")
    assert online["sessoes"][0]["entrega"]["nome"] == "Ana Souza"
    assert online["sessoes"][0]["aguardando"] == 1


async def test_entrega_taxa_do_servidor(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, token = await _cenario(client, db)
    # O navegador não manda taxa; mesmo que mandasse, seria ignorada.
    r = await _pedir(client, token, burger, {**ENTREGA, "taxa": "0.00"})
    assert r.status_code == 201, r.text
    s = r.json()["sessao"]
    assert s["taxa_entrega"] == "8.50" and s["total"] == "28.50"
    assert s["entrega"]["bairro"] == "Setor Bueno"

    # Painel: a cozinha vê só a modalidade e o bairro.
    sessao = await db.get(Sessao, s["id"])
    pedido_id = r.json()["pedido"]["id"]
    at = await criar_usuario(db, loja, "atendente", email="at@x.com")
    ha = await logar(client, loja, at)
    assert (
        await client.post(f"/api/atendente/pedidos/{pedido_id}/confirmar", headers=ha)
    ).status_code == 200
    coz = await criar_usuario(db, loja, "cozinha", email="c@x.com")
    hc = await logar(client, loja, coz)
    painel = (await client.get("/api/painel/pedidos", headers=hc)).json()["pedidos"]
    assert painel[0]["entrega"] == {"modalidade": "entrega", "bairro": "Setor Bueno"}
    assert sessao.nome_cliente == "Bruno Lima"


async def test_validacoes(client: AsyncClient, db: AsyncSession) -> None:
    _, _, burger, token = await _cenario(client, db)
    r = await _pedir(client, token, burger, None)
    assert r.json()["erro"] == "entrega_obrigatoria"
    r = await _pedir(client, token, burger, {**ENTREGA, "bairro": "Jardim Longe"})
    assert r.json()["erro"] == "bairro_fora_da_area"
    r = await _pedir(client, token, burger, {**ENTREGA, "endereco": None})
    assert r.json()["erro"] == "endereco_obrigatorio"
    r = await _pedir(client, token, burger, {**RETIRADA, "telefone": "123"})
    assert r.status_code == 422


async def test_pedido_minimo_e_modalidade(client: AsyncClient, db: AsyncSession) -> None:
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    pao = await criar_produto(db, loja, cat, "Pão", preco=Decimal("1.00"))
    await client.put(
        "/api/admin/online", json={**ONLINE, "entrega": False, "bairros": []}, headers=h
    )
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
    r = await _pedir(client, token, pao, RETIRADA, qtd="3")
    assert r.json()["erro"] == "pedido_minimo"
    r = await _pedir(client, token, pao, ENTREGA, qtd="20")
    assert r.json()["erro"] == "modalidade_indisponivel"
    assert (await _pedir(client, token, pao, RETIRADA, qtd="15")).status_code == 201


async def test_pix_antecipado_inclui_taxa(client: AsyncClient, db: AsyncSession) -> None:
    loja, _, burger, token = await _cenario(client, db, pagamento="pix")
    corpo = (await _pedir(client, token, burger, ENTREGA)).json()
    pedido = corpo["pedido"]
    assert pedido["status"] == "aguardando_pagamento"
    h = {"X-Sessao": corpo["sessao_token"]}
    r = await client.post(
        f"/api/publico/{token}/pagamentos/pix", json={"pedido_id": pedido["id"]}, headers=h
    )
    assert r.status_code == 201, r.text
    assert r.json()["valor"] == "28.50"
    pag = await db.get(Pagamento, r.json()["id"])
    await FakePixProvider({}).simular_pagamento(pag.txid)
    await client.post(f"/api/webhooks/pix/fake/{loja.slug}", json={"pix": [{"txid": pag.txid}]})
    p = await db.get(Pedido, pedido["id"])
    await db.refresh(p)
    assert p.status == "recebido"
    s = await db.get(Sessao, corpo["sessao"]["id"])
    await db.refresh(s)
    assert s.total_pago == Decimal("28.50")


async def test_cada_pedido_online_tem_sua_conta(client: AsyncClient, db: AsyncSession) -> None:
    _, _, burger, token = await _cenario(client, db)
    a = (await _pedir(client, token, burger, RETIRADA)).json()
    b = (await _pedir(client, token, burger, ENTREGA)).json()
    assert a["sessao"]["id"] != b["sessao"]["id"]
    # Um aparelho não enxerga o pedido do outro.
    r = await client.get(f"/api/publico/{token}/sessao", headers={"X-Sessao": a["sessao_token"]})
    assert r.json()["entrega"]["nome"] == "Ana Souza"
    r = await client.get(f"/api/publico/{token}/sessao")
    assert r.status_code == 404


async def test_lgpd_apaga_contato(client: AsyncClient, db: AsyncSession) -> None:
    loja, _, burger, token = await _cenario(client, db)
    sid = (await _pedir(client, token, burger, ENTREGA)).json()["sessao"]["id"]
    s = await db.get(Sessao, sid)
    s.status = "fechada"
    s.fechada_em = datetime.now(UTC) - timedelta(days=31)
    await db.commit()
    await expirar_sessoes_inativas(db, loja, datetime.now(UTC))
    await db.commit()
    await db.refresh(s)
    assert s.nome_cliente is None
    assert s.entrega == {"modalidade": "entrega", "bairro": "Setor Bueno"}


async def test_outra_loja_nao_usa_link(client: AsyncClient, db: AsyncSession) -> None:
    await _cenario(client, db)
    outra = await criar_loja(db, slug="outra")
    r = await client.get(f"/api/publico/lojas/{outra.slug}/online")
    assert r.status_code == 404
