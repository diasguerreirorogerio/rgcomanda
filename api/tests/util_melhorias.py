"""Ajudantes comuns aos testes das melhorias (conta, caixa e fechamento)."""

from decimal import Decimal
from typing import Any

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fabrica import (
    chave,
    criar_categoria,
    criar_loja,
    criar_ponto,
    criar_produto,
    criar_usuario,
    logar,
)


async def cenario(db: AsyncSession, client: AsyncClient, perfil: str = "gerente", **config: Any):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    loja.config = {**loja.config, **config}
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    refri = await criar_produto(
        db, loja, cat, "Refri", preco=Decimal("6.50"), setor_preparo="nenhum"
    )
    mesa = await criar_ponto(db, loja, "Mesa 01")
    u = await criar_usuario(db, loja, perfil)
    h = await logar(client, loja, u)
    return loja, h, u, cat, burger, refri, mesa


async def pedir(client: AsyncClient, ponto, *itens, **extra) -> dict:  # type: ignore[no-untyped-def]
    corpo = {"itens": [{"produto_id": str(p.id), "quantidade": q} for p, q in itens], **extra}
    r = await client.post(f"/api/publico/{ponto.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    return r.json()


async def abrir_turno(client: AsyncClient, h: dict) -> dict:
    r = await client.post("/api/caixa/turnos", json={"valor_abertura": "100.00"}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def conta(client: AsyncClient, h: dict, sid: str) -> dict:
    r = await client.get(f"/api/caixa/sessoes/{sid}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def pagar_e_fechar(client: AsyncClient, h: dict, sid: str, metodo: str = "dinheiro") -> dict:
    c = await conta(client, h, sid)
    if c["pendente"] != "0.00":
        extra = {"recebido": c["pendente"]} if metodo == "dinheiro" else {}
        r = await client.post(
            f"/api/caixa/sessoes/{sid}/pagamentos",
            json={"metodo": metodo, "valor": c["pendente"], **extra},
            headers=h,
        )
        assert r.status_code == 201, r.text
    c = await conta(client, h, sid)
    if c["status"] != "fechada":
        r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
        assert r.status_code == 200, r.text
        c = r.json()
    return c
