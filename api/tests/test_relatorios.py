"""Fase 9: relatórios da loja e CSV."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Pedido
from app.services.relatorios import para_csv
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_loja,
    criar_ponto,
    criar_produto,
    criar_usuario,
    logar,
)


async def _cenario(db: AsyncSession, client: AsyncClient):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    loja.config = {**loja.config, "taxa_servico_pct": "0"}
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    refri = await criar_produto(
        db, loja, cat, "Refri", preco=Decimal("6.50"), setor_preparo="nenhum"
    )
    mesa = await criar_ponto(db, loja, "Mesa 01")
    gerente = await criar_usuario(db, loja, "gerente")
    return loja, await logar(client, loja, gerente), burger, refri, mesa


async def _pedido(client: AsyncClient, ponto, *itens):  # type: ignore[no-untyped-def]
    corpo = {"itens": [{"produto_id": str(p.id), "quantidade": q} for p, q in itens]}
    r = await client.post(f"/api/publico/{ponto.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    return r.json()


async def test_relatorios_do_periodo(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, refri, mesa = await _cenario(db, client)
    p1 = await _pedido(client, mesa, (burger, "2"), (refri, "1"))
    await _pedido(client, mesa, (refri, "2"))
    # Cancela o refri do primeiro pedido.
    item = next(i for i in p1["pedido"]["itens"] if i["nome"] == "Refri")
    r = await client.post(
        f"/api/atendente/itens/{item['id']}/cancelar",
        json={"motivo": "Cliente desistiu"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    # Um pedido antigo fica fora do período.
    antigo = await _pedido(client, mesa, (burger, "1"))
    await db.execute(
        update(Pedido)
        .where(Pedido.id == antigo["pedido"]["id"])
        .values(criado_em=datetime.now(UTC) - timedelta(days=60))
    )
    await db.commit()

    r = await client.get("/api/admin/relatorios", headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["resumo"]["pedidos"] == 2
    assert d["resumo"]["vendas"] == "53.00"  # 2×20 + 2×6,50
    assert d["resumo"]["itens_cancelados"] == 1 and d["resumo"]["valor_cancelado"] == "6.50"
    assert len(d["dias"]) == 30 and d["dias"][-1]["total"] == "53.00"
    hoje = datetime.now(ZoneInfo("America/Sao_Paulo"))
    assert d["horas"][hoje.hour]["pedidos"] == 2
    assert [(x["produto"], x["quantidade"], x["total"]) for x in d["produtos"]] == [
        ("Burger", "2", "40.00"),
        ("Refri", "2", "13.00"),
    ]
    origem = {x["origem"]: x for x in d["origem"]}
    assert origem["qr"]["pedidos"] == 2 and origem["atendente"]["pedidos"] == 0
    c = d["cancelamentos"][0]
    assert c["item"] == "Refri" and c["motivo"] == "Cliente desistiu" and c["valor"] == "6.50"

    # Período que inclui o pedido antigo.
    de = (hoje - timedelta(days=90)).date().isoformat()
    d = (await client.get(f"/api/admin/relatorios?de={de}", headers=h)).json()
    assert d["resumo"]["pedidos"] == 3


async def test_ticket_medio_e_pagamentos(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, _, mesa = await _cenario(db, client)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    caixa = await criar_usuario(db, loja, "caixa", email="cx@x.com")
    hc = await logar(client, loja, caixa)
    await client.post("/api/caixa/turnos", json={"valor_abertura": "0.00"}, headers=hc)
    await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos",
        json={"metodo": "credito", "valor": "20.00"},
        headers=hc,
    )
    assert (await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=hc)).status_code == 200
    d = (await client.get("/api/admin/relatorios", headers=h)).json()
    assert d["resumo"]["contas_fechadas"] == 1 and d["resumo"]["ticket_medio"] == "20.00"
    assert d["pagamentos"] == [
        {"metodo": "credito", "nome": "Crédito", "quantidade": 1, "total": "20.00"}
    ]


async def test_csv(client: AsyncClient, db: AsyncSession) -> None:
    _, h, burger, _, mesa = await _cenario(db, client)
    await _pedido(client, mesa, (burger, "3"))
    r = await client.get("/api/admin/relatorios/produtos.csv", headers=h)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    linhas = r.content.decode("utf-8-sig").splitlines()
    assert linhas[0] == "produto;quantidade;total;vezes"
    assert linhas[1] == "Burger;3;60,00;1"
    assert (await client.get("/api/admin/relatorios/xpto.csv", headers=h)).status_code == 404


def test_csv_neutraliza_formula() -> None:
    texto = para_csv([{"motivo": '=HYPERLINK("x")', "valor": "-1.50"}], ["motivo", "valor"])
    assert "'=HYPERLINK" in texto and "-1,50" in texto


async def test_periodo_invalido_e_permissao(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, *_ = await _cenario(db, client)
    r = await client.get("/api/admin/relatorios?de=2026-02-01&ate=2026-01-01", headers=h)
    assert r.status_code == 422
    r = await client.get("/api/admin/relatorios?de=2024-01-01&ate=2026-01-01", headers=h)
    assert r.status_code == 422
    caixa = await criar_usuario(db, loja, "caixa", email="c2@x.com")
    hc = await logar(client, loja, caixa)
    assert (await client.get("/api/admin/relatorios", headers=hc)).status_code == 403


async def test_isolamento(client: AsyncClient, db: AsyncSession) -> None:
    _, _, burger, _, mesa = await _cenario(db, client)
    await _pedido(client, mesa, (burger, "1"))
    outra = await criar_loja(db)
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono"))
    d = (await client.get("/api/admin/relatorios", headers=ho)).json()
    assert d["resumo"]["pedidos"] == 0 and d["produtos"] == []
