"""Couvert artístico, consumação mínima e rodízio (preço por pessoa)."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fabrica import (
    criar_categoria,
    criar_loja,
    criar_ponto,
    criar_produto,
    criar_usuario,
    logar,
)
from tests.util_melhorias import abrir_turno, cenario, conta, pagar_e_fechar, pedir


async def test_couvert_por_pessoa_e_caixa_tira(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(
        db, client, couvert_valor="8.00", taxa_servico_pct="10"
    )
    p = await pedir(client, mesa, (burger, 1))
    s = p["sessao"]
    # Sem pessoas informadas, conta 1.
    assert s["couvert"] == "8.00" and s["taxa_servico"] == "2.00" and s["total"] == "30.00"
    r = await client.patch(f"/api/atendente/sessoes/{s['id']}", json={"pessoas": 3}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["couvert"] == "24.00" and r.json()["total"] == "46.00"

    r = await client.put(
        f"/api/caixa/sessoes/{s['id']}/couvert", json={"cobrar_couvert": False}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json()["couvert"] == "0.00" and r.json()["total"] == "22.00"
    r = await client.put(
        f"/api/caixa/sessoes/{s['id']}/couvert", json={"cobrar_couvert": True}, headers=h
    )
    assert r.json()["couvert"] == "24.00"


async def test_couvert_so_em_mesa(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, _, _ = await cenario(db, client, couvert_valor="8.00")
    balcao = await criar_ponto(db, loja, "Balcão", tipo="balcao")
    p = await pedir(client, balcao, (burger, 1))
    assert p["sessao"]["couvert"] == "0.00" and p["sessao"]["total"] == "20.00"


async def test_consumacao_minima(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(
        db, client, consumacao_minima_valor="30.00", taxa_servico_pct="0"
    )
    p = await pedir(client, mesa, (refri, 1))
    sid = p["sessao"]["id"]
    await client.patch(f"/api/atendente/sessoes/{sid}", json={"pessoas": 2}, headers=h)
    c = await conta(client, h, sid)
    # Mínimo 2 × 30 = 60; consumiu 6,50: complemento de 53,50.
    assert c["consumacao_complemento"] == "53.50" and c["total"] == "60.00"
    await pedir(client, mesa, (burger, 3))
    c = await conta(client, h, sid)
    assert c["consumacao_complemento"] == "0.00" and c["total"] == "66.50"
    await abrir_turno(client, h)
    assert (await pagar_e_fechar(client, h, sid))["status"] == "fechada"


async def test_config_valida(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, *_ = await cenario(db, client, perfil="dono")
    cfg = (await client.get("/api/admin/config", headers=h)).json()
    cfg.pop("pix_ativo")
    assert cfg["couvert_valor"] == "0.00" and cfg["google_avaliacao_nota_minima"] == 5
    r = await client.put(
        "/api/admin/config",
        json={**cfg, "couvert_valor": "12.5", "consumacao_minima_valor": "40"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["couvert_valor"] == "12.50" and r.json()["consumacao_minima_valor"] == "40.00"


async def _rodizio(client: AsyncClient, h: dict, categorias: list[str], **extra) -> dict:  # type: ignore[no-untyped-def]
    corpo = {
        "nome": "Pizza",
        "preco_adulto": "59.90",
        "preco_crianca": "29.90",
        "categorias": categorias,
        **extra,
    }
    r = await client.post("/api/admin/rodizios", json=corpo, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def test_rodizio_na_mesa(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, _, mesa = await cenario(db, client, taxa_servico_pct="10")
    bebidas = await criar_categoria(db, loja, "Bebidas")
    suco = await criar_produto(
        db, loja, bebidas, "Suco", preco=Decimal("9.00"), setor_preparo="nenhum"
    )
    rod = await _rodizio(client, h, [str(cat.id)])
    assert rod["categorias"] == [str(cat.id)]

    r = await client.get("/api/atendente/rodizios", headers=h)
    assert [x["nome"] for x in r.json()] == ["Pizza"]
    # Mesa sem conta: o rodízio abre a conta.
    r = await client.post(
        f"/api/atendente/pontos/{mesa.id}/rodizio",
        json={"rodizio_id": rod["id"], "adultos": 2, "criancas": 1},
        headers=h,
    )
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["rodizio"]["valor"] == "149.70" and s["rodizio"]["adultos"] == 2
    assert s["taxa_servico"] == "14.97" and s["total"] == "164.67"

    # Itens da categoria incluída saem a R$ 0; bebida é cobrada.
    p = await pedir(client, mesa, (burger, 3), (suco, 2))
    itens = {i["nome"]: i for i in p["pedido"]["itens"]}
    assert itens["Burger"]["total"] == "0.00" and itens["Burger"]["rodizio"] is True
    assert itens["Suco"]["total"] == "18.00" and itens["Suco"]["rodizio"] is False
    assert p["sessao"]["subtotal"] == "18.00"
    assert p["sessao"]["total"] == str(Decimal("167.70") + Decimal("16.77"))

    # Mudar as pessoas recalcula; tirar o rodízio com itens lançados, não.
    sid = s["id"]
    r = await client.put(
        f"/api/atendente/sessoes/{sid}/rodizio",
        json={"rodizio_id": rod["id"], "adultos": 3, "criancas": 0},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["rodizio"]["valor"] == "179.70"
    r = await client.put(
        f"/api/atendente/sessoes/{sid}/rodizio", json={"rodizio_id": None}, headers=h
    )
    assert r.status_code == 409 and r.json()["erro"] == "rodizio_com_itens"

    # Preço novo não mexe na mesa aberta.
    r = await client.put(
        f"/api/admin/rodizios/{rod['id']}",
        json={"nome": "Pizza", "preco_adulto": "79.90", "categorias": [str(cat.id)]},
        headers=h,
    )
    assert r.status_code == 200 and r.json()["preco_crianca"] is None
    assert (await conta(client, h, sid))["rodizio"]["valor"] == "179.70"

    await abrir_turno(client, h)
    c = await pagar_e_fechar(client, h, sid)
    assert c["status"] == "fechada"

    # Rodízio entra na margem como receita.
    dados = (await client.get("/api/admin/margem", headers=h)).json()
    assert dados["totais"]["receita_rodizio"] == "179.70"


async def test_rodizio_regras(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, _, mesa = await cenario(db, client)
    rod = await _rodizio(client, h, [str(cat.id)], preco_crianca=None)
    r = await client.post(
        f"/api/atendente/pontos/{mesa.id}/rodizio",
        json={"rodizio_id": rod["id"], "adultos": 1, "criancas": 1},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["erro"] == "sem_preco_crianca"
    balcao = await criar_ponto(db, loja, "Balcão", tipo="balcao")
    r = await client.post(
        f"/api/atendente/pontos/{balcao.id}/rodizio",
        json={"rodizio_id": rod["id"], "adultos": 1},
        headers=h,
    )
    assert r.status_code == 409 and r.json()["erro"] == "rodizio_so_mesa"
    # Sem itens no rodízio, dá para tirar.
    r = await client.post(
        f"/api/atendente/pontos/{mesa.id}/rodizio",
        json={"rodizio_id": rod["id"], "adultos": 2},
        headers=h,
    )
    sid = r.json()["id"]
    r = await client.put(
        f"/api/atendente/sessoes/{sid}/rodizio", json={"rodizio_id": None}, headers=h
    )
    assert r.status_code == 200 and r.json()["rodizio"] is None and r.json()["total"] == "0.00"
    # Nome repetido e categoria de outra loja.
    r = await client.post(
        "/api/admin/rodizios",
        json={"nome": "pizza", "preco_adulto": "10", "categorias": [str(cat.id)]},
        headers=h,
    )
    assert r.status_code == 409
    outra = await criar_loja(db, slug="outra-rodizio")
    cat_alheia = await criar_categoria(db, outra)
    r = await client.post(
        "/api/admin/rodizios",
        json={"nome": "Sushi", "preco_adulto": "10", "categorias": [str(cat_alheia.id)]},
        headers=h,
    )
    assert r.status_code == 422
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono"))
    assert (await client.get("/api/admin/rodizios", headers=ho)).json() == []
    r = await client.put(
        f"/api/atendente/sessoes/{sid}/rodizio",
        json={"rodizio_id": rod["id"], "adultos": 1},
        headers=ho,
    )
    assert r.status_code == 404


async def test_juntar_mesas_com_rodizio(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0")
    mesa2 = await criar_ponto(db, loja, "Mesa 02")
    rod = await _rodizio(client, h, [str(cat.id)])
    a = (
        await client.post(
            f"/api/atendente/pontos/{mesa.id}/rodizio",
            json={"rodizio_id": rod["id"], "adultos": 2},
            headers=h,
        )
    ).json()
    b = (
        await client.post(
            f"/api/atendente/pontos/{mesa2.id}/rodizio",
            json={"rodizio_id": rod["id"], "adultos": 1, "criancas": 1},
            headers=h,
        )
    ).json()
    r = await client.post(
        "/api/atendente/sessoes/juntar",
        json={"destino_id": a["id"], "origens": [b["id"]]},
        headers=h,
    )
    assert r.status_code == 200, r.text
    c = await conta(client, h, a["id"])
    assert c["rodizio"]["adultos"] == 3 and c["rodizio"]["criancas"] == 1
    assert c["rodizio"]["valor"] == "209.60" and c["total"] == "209.60"
