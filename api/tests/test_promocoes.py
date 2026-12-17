"""Promoções (preço por horário) e cupons de desconto."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.promocoes import preco_com_promocao
from tests.fabrica import chave
from tests.util_melhorias import abrir_turno, cenario, conta, pagar_e_fechar, pedir


def test_preco_com_promocao_por_horario() -> None:
    promos = [
        {
            "nome": "Happy hour",
            "tipo": "percentual",
            "valor": "50",
            "produtos": ["p1"],
            "categorias": [],
            "horario": {"inicio": "17:00", "fim": "19:00"},
        },
        {
            "nome": "Fixo",
            "tipo": "preco_fixo",
            "valor": "12.00",
            "produtos": [],
            "categorias": ["c1"],
            "horario": None,
        },
    ]
    # 18h em São Paulo = 21h UTC
    dentro = datetime(2026, 12, 17, 21, 0, tzinfo=UTC)
    fora = datetime(2026, 12, 17, 15, 0, tzinfo=UTC)
    fuso = "America/Sao_Paulo"
    assert preco_com_promocao(promos, "p1", "c9", Decimal("20.00"), dentro, fuso) == (
        Decimal("10.00"),
        "Happy hour",
    )
    assert preco_com_promocao(promos, "p1", "c9", Decimal("20.00"), fora, fuso) == (
        Decimal("20.00"),
        None,
    )
    # As duas valem: fica o menor preço.
    assert preco_com_promocao(promos, "p1", "c1", Decimal("20.00"), dentro, fuso)[0] == Decimal(
        "10.00"
    )
    assert preco_com_promocao(promos, "p1", "c1", Decimal("20.00"), fora, fuso) == (
        Decimal("12.00"),
        "Fixo",
    )
    # Promoção nunca aumenta o preço.
    assert preco_com_promocao(promos, "x", "c1", Decimal("8.00"), fora, fuso) == (
        Decimal("8.00"),
        None,
    )


async def test_promocao_no_cardapio_e_no_pedido(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    r = await client.post(
        "/api/admin/promocoes",
        json={
            "nome": "Burger da casa",
            "tipo": "percentual",
            "valor": "25",
            "produtos": [str(burger.id)],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    promo_id = r.json()["id"]

    r = await client.get(f"/api/publico/{mesa.qr_token}/cardapio")
    produtos = {p["nome"]: p for c in r.json()["categorias"] for p in c["produtos"]}
    assert produtos["Burger"]["preco_promocional"] == "15.00"
    assert produtos["Burger"]["promocao"] == "Burger da casa"
    assert "preco_promocional" not in produtos["Refri"]

    criado = await pedir(client, mesa, (burger, "2"), (refri, "1"))
    itens = {i["nome"]: i for i in criado["pedido"]["itens"]}
    assert itens["Burger"]["preco_unitario"] == "15.00"
    assert itens["Burger"]["preco_original"] == "20.00"
    assert itens["Burger"]["promocao"] == "Burger da casa"
    assert criado["sessao"]["subtotal"] == "36.50"

    # Desligada: volta ao preço normal no próximo pedido.
    r = await client.put(
        f"/api/admin/promocoes/{promo_id}",
        json={
            "nome": "Burger da casa",
            "tipo": "percentual",
            "valor": "25",
            "produtos": [str(burger.id)],
            "ativo": False,
        },
        headers=h,
    )
    assert r.status_code == 200, r.text
    criado = await pedir(client, mesa, (burger, "1"))
    assert criado["pedido"]["itens"][0]["preco_unitario"] == "20.00"
    assert criado["pedido"]["itens"][0]["promocao"] is None

    r = await client.post(
        "/api/admin/promocoes",
        json={"nome": "Errada", "tipo": "percentual", "valor": "10", "produtos": []},
        headers=h,
    )
    assert r.status_code == 422


async def test_promocao_fora_da_validade_nao_vale(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    amanha = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    r = await client.post(
        "/api/admin/promocoes",
        json={
            "nome": "Amanhã",
            "tipo": "preco_fixo",
            "valor": "5.00",
            "categorias": [str(cat.id)],
            "valida_de": amanha,
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    criado = await pedir(client, mesa, (burger, "1"))
    assert criado["pedido"]["itens"][0]["preco_unitario"] == "20.00"


async def test_cupom_no_caixa_conta_uso_ao_fechar(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    r = await client.post(
        "/api/admin/cupons",
        json={
            "codigo": "bem vindo10",
            "tipo": "percentual",
            "valor": "10",
            "pedido_minimo": "30.00",
            "limite_usos": 1,
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    cupom = r.json()
    assert cupom["codigo"] == "BEMVINDO10"

    await abrir_turno(client, h)
    criado = await pedir(client, mesa, (burger, "1"))
    sid = criado["sessao"]["id"]
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/cupom", json={"codigo": "bemvindo10"}, headers=h
    )
    assert r.status_code == 422
    assert r.json()["erro"] == "cupom_pedido_minimo"

    await pedir(client, mesa, (burger, "1"))
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/cupom", json={"codigo": "bemvindo10"}, headers=h
    )
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["cupom_codigo"] == "BEMVINDO10"
    assert c["cupom_desconto"] == "4.00"
    assert Decimal(c["total"]) == Decimal(c["subtotal"]) + Decimal(c["taxa_servico"]) - Decimal(
        "4.00"
    )

    # O desconto acompanha a conta.
    await pedir(client, mesa, (refri, "2"))
    c = await conta(client, h, sid)
    assert c["cupom_desconto"] == "5.30"

    fechada = await pagar_e_fechar(client, h, sid)
    assert fechada["status"] == "fechada"
    r = await client.get("/api/admin/cupons", headers=h)
    assert r.json()[0]["usos"] == 1

    # Esgotado na próxima conta.
    criado = await pedir(client, mesa, (burger, "2"))
    r = await client.post(
        f"/api/caixa/sessoes/{criado['sessao']['id']}/cupom",
        json={"codigo": "BEMVINDO10"},
        headers=h,
    )
    assert r.status_code == 422
    assert r.json()["erro"] == "cupom_esgotado"


async def test_cupom_pelo_cliente_e_remocao(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    r = await client.post(
        "/api/admin/cupons",
        json={"codigo": "MENOS5", "tipo": "valor", "valor": "5.00"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/admin/cupons",
        json={"codigo": "menos5", "tipo": "valor", "valor": "1.00"},
        headers=h,
    )
    assert r.status_code == 409

    criado = await pedir(client, mesa, (burger, "1"))
    xs = (
        {"X-Sessao": criado["sessao"]["token_cliente"]}
        if "token_cliente" in criado["sessao"]
        else {}
    )
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/cupom", json={"codigo": "nada"}, headers={**chave(), **xs}
    )
    assert r.status_code == 422
    assert r.json()["erro"] == "cupom_invalido"
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/cupom", json={"codigo": "menos5"}, headers={**chave(), **xs}
    )
    assert r.status_code == 200, r.text
    assert r.json()["cupom_desconto"] == "5.00"

    sid = criado["sessao"]["id"]
    r = await client.delete(f"/api/caixa/sessoes/{sid}/cupom", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["cupom_desconto"] == "0.00"
    assert r.json()["cupom_codigo"] is None
