"""Validade e lotes no estoque: o primeiro que vence sai primeiro."""

from datetime import timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import LoteInsumo
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_ponto,
    criar_produto,
    dono_logado,
    hoje_na_loja,
)


async def _cenario(client: AsyncClient, db: AsyncSession):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    r = await client.post(
        "/api/admin/estoque/insumos", json={"nome": "Leite", "unidade": "l"}, headers=h
    )
    leite = r.json()["id"]
    return loja, h, leite


async def _entrada(client, h, insumo, qtd, dias, lote=None):  # type: ignore[no-untyped-def]
    r = await client.post(
        f"/api/admin/estoque/insumos/{insumo}/movimentos",
        json={
            "tipo": "entrada",
            "quantidade": qtd,
            "validade": (hoje_na_loja() + timedelta(days=dias)).isoformat(),
            "lote": lote,
        },
        headers=h,
    )
    assert r.status_code == 201, r.text


async def _saldos(db: AsyncSession, insumo: str) -> list[str]:
    lotes = await db.scalars(
        select(LoteInsumo).where(LoteInsumo.insumo_id == insumo).order_by(LoteInsumo.validade)
    )
    return [f"{lote.saldo.normalize():f}" for lote in lotes]


async def test_entrada_com_validade_vira_lote_e_perda_sai_do_que_vence_antes(
    db: AsyncSession, client: AsyncClient
) -> None:
    _, h, leite = await _cenario(client, db)
    await _entrada(client, h, leite, "10", 20, "L2")
    await _entrada(client, h, leite, "5", 2, "L1")
    # Entrada sem validade não cria lote.
    r = await client.post(
        f"/api/admin/estoque/insumos/{leite}/movimentos",
        json={"tipo": "entrada", "quantidade": "3"},
        headers=h,
    )
    assert r.json()["saldo"] == "18"
    lotes = (await client.get(f"/api/admin/estoque/insumos/{leite}/lotes", headers=h)).json()
    assert [lote["codigo"] for lote in lotes] == ["L1", "L2"]

    r = await client.post(
        f"/api/admin/estoque/insumos/{leite}/movimentos",
        json={"tipo": "perda", "quantidade": "7", "motivo": "derramou"},
        headers=h,
    )
    assert r.json()["saldo"] == "11"
    assert await _saldos(db, leite) == ["0", "8"]

    # Contagem menor que a soma dos lotes desconta também dos lotes.
    await client.post(
        f"/api/admin/estoque/insumos/{leite}/movimentos",
        json={"tipo": "contagem", "quantidade": "6"},
        headers=h,
    )
    assert await _saldos(db, leite) == ["0", "6"]


async def test_pedido_baixa_do_lote_que_vence_primeiro(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, leite = await _cenario(client, db)
    cat = await criar_categoria(db, loja)
    cafe = await criar_produto(db, loja, cat, "Café com leite", preco=Decimal("8.00"))
    mesa = await criar_ponto(db, loja)
    await client.put(
        f"/api/admin/estoque/produtos/{cafe.id}/ficha",
        json=[{"insumo_id": leite, "quantidade": "0.2"}],
        headers=h,
    )
    await _entrada(client, h, leite, "1", 10)
    await _entrada(client, h, leite, "0.5", 1)
    corpo = {"itens": [{"produto_id": str(cafe.id), "quantidade": 3}]}
    r = await client.post(f"/api/publico/{mesa.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    assert await _saldos(db, leite) == ["0", "0.9"]


async def test_aviso_de_validade_e_descarte(db: AsyncSession, client: AsyncClient) -> None:
    _, h, leite = await _cenario(client, db)
    await _entrada(client, h, leite, "4", -1, "VENCIDO")
    await _entrada(client, h, leite, "2", 2, "PERTO")
    await _entrada(client, h, leite, "9", 30, "LONGE")

    r = await client.get("/api/admin/estoque/validades", headers=h)
    corpo = r.json()
    assert corpo["aviso_validade_dias"] == 3
    assert [(x["codigo"], x["vencido"]) for x in corpo["lotes"]] == [
        ("VENCIDO", True),
        ("PERTO", False),
    ]
    r = await client.put(
        "/api/admin/estoque/validades/config", json={"aviso_validade_dias": 40}, headers=h
    )
    assert r.json()["aviso_validade_dias"] == 40
    assert len((await client.get("/api/admin/estoque/validades", headers=h)).json()["lotes"]) == 3

    vencido = corpo["lotes"][0]["id"]
    r = await client.post(f"/api/admin/estoque/lotes/{vencido}/descartar", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["saldo"] == "0" and r.json()["descartado_em"]
    insumos = (await client.get("/api/admin/estoque/insumos", headers=h)).json()
    assert insumos[0]["saldo"] == "11"
    movs = (await client.get(f"/api/admin/estoque/movimentos?insumo_id={leite}", headers=h)).json()
    assert any("VENCIDO" in (m["motivo"] or "") for m in movs)
    r = await client.post(f"/api/admin/estoque/lotes/{vencido}/descartar", headers=h)
    assert r.json()["erro"] == "lote_vazio"

    # Outra loja não vê nem descarta.
    _, h2 = await dono_logado(client, db)
    assert (await client.get("/api/admin/estoque/validades", headers=h2)).json()["lotes"] == []
    r = await client.post(
        f"/api/admin/estoque/lotes/{corpo['lotes'][1]['id']}/descartar", headers=h2
    )
    assert r.status_code == 404
