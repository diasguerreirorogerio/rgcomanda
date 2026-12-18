"""Combos: produto que junta outros, com preço próprio."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fabrica import criar_produto
from tests.util_melhorias import cenario, pedir


async def _combo(db, client):  # type: ignore[no-untyped-def]
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    combo = await criar_produto(db, loja, cat, "Combo Burger", preco=Decimal("24.00"))
    r = await client.put(
        f"/api/admin/produtos/{combo.id}/combo",
        json={"itens": [{"produto_id": str(burger.id)}, {"produto_id": str(refri.id)}]},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert [i["nome"] for i in r.json()["itens"]] == ["Burger", "Refri"]
    return loja, h, cat, burger, refri, mesa, combo


async def test_combo_no_cardapio_pedido_e_painel(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, cat, burger, refri, mesa, combo = await _combo(db, client)

    r = await client.get(f"/api/publico/{mesa.qr_token}/cardapio")
    produtos = {p["nome"]: p for c in r.json()["categorias"] for p in c["produtos"]}
    assert produtos["Combo Burger"]["inclui"] == [
        {"nome": "Burger", "quantidade": "1"},
        {"nome": "Refri", "quantidade": "1"},
    ]
    assert produtos["Burger"]["inclui"] is None

    criado = await pedir(client, mesa, (combo, "2"))
    item = criado["pedido"]["itens"][0]
    assert item["total"] == "48.00"
    assert [c["nome"] for c in item["componentes"]] == ["Burger", "Refri"]

    r = await client.get("/api/painel/pedidos", headers=h)
    assert r.status_code == 200, r.text
    itens = (
        [i for p in r.json()["pedidos"] for i in p["itens"]]
        if isinstance(r.json(), dict)
        else [i for p in r.json() for i in p["itens"]]
    )
    assert itens[0]["inclui"] == ["1x Burger", "1x Refri"]

    r = await client.get("/api/admin/combos", headers=h)
    assert r.json()[0]["nome"] == "Combo Burger"


async def test_combo_esgota_quando_uma_parte_acaba(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, cat, burger, refri, mesa, combo = await _combo(db, client)
    refri.disponivel = False
    await db.commit()
    r = await client.patch(f"/api/admin/produtos/{refri.id}", json={"disponivel": False}, headers=h)
    assert r.status_code == 200, r.text

    r = await client.get(f"/api/publico/{mesa.qr_token}/cardapio")
    produtos = {p["nome"]: p for c in r.json()["categorias"] for p in c["produtos"]}
    assert produtos["Combo Burger"]["disponivel"] is False

    from tests.fabrica import chave

    r = await client.post(
        f"/api/publico/{mesa.qr_token}/pedidos",
        json={"itens": [{"produto_id": str(combo.id), "quantidade": "1"}]},
        headers=chave(),
    )
    assert r.status_code == 409
    assert r.json()["detalhes"]["itens"][0]["erro"] == "produto_indisponivel"


async def test_combo_baixa_estoque_das_partes(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, cat, burger, refri, mesa, combo = await _combo(db, client)
    r = await client.post(
        "/api/admin/estoque/insumos", json={"nome": "Pão", "unidade": "un"}, headers=h
    )
    pao = r.json()["id"]
    r = await client.post(
        f"/api/admin/estoque/insumos/{pao}/movimentos",
        json={"tipo": "entrada", "quantidade": "10"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    r = await client.put(
        f"/api/admin/estoque/produtos/{burger.id}/ficha",
        json=[{"insumo_id": pao, "quantidade": "1"}],
        headers=h,
    )
    assert r.status_code == 200, r.text

    await pedir(client, mesa, (combo, "3"))
    saldos = {
        i["id"]: i["saldo"]
        for i in (await client.get("/api/admin/estoque/insumos", headers=h)).json()
    }
    assert Decimal(saldos[pao]) == Decimal("7")


async def test_combo_regras(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, cat, burger, refri, mesa, combo = await _combo(db, client)
    outro = await criar_produto(db, loja, cat, "Combo duplo", preco=Decimal("40.00"))
    r = await client.put(
        f"/api/admin/produtos/{outro.id}/combo",
        json={"itens": [{"produto_id": str(combo.id)}]},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["erro"] == "combo_invalido"
    r = await client.put(
        f"/api/admin/produtos/{burger.id}/combo",
        json={"itens": [{"produto_id": str(refri.id)}]},
        headers=h,
    )
    assert r.status_code == 422
    r = await client.put(
        f"/api/admin/produtos/{combo.id}/combo",
        json={"itens": [{"produto_id": str(combo.id)}]},
        headers=h,
    )
    assert r.status_code == 422
    r = await client.put(f"/api/admin/produtos/{combo.id}/combo", json={"itens": []}, headers=h)
    assert r.status_code == 200 and r.json()["itens"] == []
