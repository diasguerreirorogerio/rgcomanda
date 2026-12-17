"""Pedidos do iFood no painel da cozinha (iFood de teste e contrato HTTP)."""

import json

import httpx
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Pagamento, Pedido, PedidoIfood, Sessao
from app.services import ifood
from app.services.mensageria.ifood import (
    IfoodApi,
    _tokens,
    fake_acoes,
    fake_evento,
    fake_novo_pedido,
)
from app.worker import receber_ifood
from tests.util_melhorias import cenario

PEDIDO = {
    "displayId": "4321",
    "orderType": "DELIVERY",
    "customer": {"name": "Maria Cliente", "phone": {"localizer": "11223344"}},
    "items": [
        {
            "name": "Burger",
            "externalCode": "BRG",
            "quantity": 2,
            "unitPrice": 25.0,
            "totalPrice": 54.0,
            "options": [
                {
                    "name": "Bacon",
                    "quantity": 1,
                    "unitPrice": 4.0,
                    "price": 4.0,
                    "groupName": "Extras",
                }
            ],
        },
        {"name": "Item sem cadastro", "quantity": 1, "unitPrice": 10.0, "totalPrice": 10.0},
    ],
    "total": {"subTotal": 64.0, "deliveryFee": 6.0, "benefits": 5.0, "orderAmount": 65.0},
    "delivery": {"deliveryAddress": {"formattedAddress": "Rua A, 10", "neighborhood": "Centro"}},
}


async def _ligar(db: AsyncSession, client: AsyncClient):  # type: ignore[no-untyped-def]
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    burger.codigo = "BRG"
    await db.commit()
    r = await client.put("/api/admin/ifood", json={"provedor": "fake"}, headers=h)
    assert r.status_code == 200, r.text
    return loja, h, burger


async def test_pedido_do_ifood_chega_na_cozinha(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, burger = await _ligar(db, client)
    order_id = await fake_novo_pedido(loja.id, json.loads(json.dumps(PEDIDO)))

    assert await receber_ifood({}) >= 1
    assert await receber_ifood({}) == 0  # idempotente: o evento já foi confirmado

    reg = await db.scalar(select(PedidoIfood).where(PedidoIfood.ifood_id == order_id))
    assert reg is not None and reg.codigo_exibicao == "4321"
    assert reg.status_ifood == "CONFIRMED" and reg.acao_pendente is None
    pedido = await db.scalar(select(Pedido).where(Pedido.id == reg.pedido_id))
    assert pedido.origem == "ifood" and pedido.status == "recebido"
    assert str(pedido.total) == "64.00"
    sessao = await db.scalar(select(Sessao).where(Sessao.id == pedido.sessao_id))
    assert str(sessao.total) == "65.00"  # 64 + 6 de entrega - 5 de desconto do iFood
    assert sessao.entrega["modalidade"] == "entrega" and sessao.entrega["bairro"] == "Centro"
    pag = await db.scalar(select(Pagamento).where(Pagamento.sessao_id == sessao.id))
    assert pag.metodo == "ifood" and pag.status == "pago" and str(pag.valor) == "65.00"

    r = await client.get("/api/painel/pedidos", headers=h)
    corpo = r.json()
    pedidos = corpo["pedidos"] if isinstance(corpo, dict) else corpo
    assert any(p["id"] == str(pedido.id) for p in pedidos)

    r = await client.get("/api/admin/ifood/pedidos", headers=h)
    assert r.json()[0]["sem_cadastro"] == ["Item sem cadastro"]
    assert r.json()[0]["numero"] == pedido.numero

    # Cozinha marca pronto: o iFood é avisado.
    r = await client.patch(f"/api/painel/pedidos/{pedido.id}", json={"status": "pronto"}, headers=h)
    assert r.status_code == 200, r.text
    await receber_ifood({})
    acoes = [a["acao"] for a in await fake_acoes(loja.id)]
    assert acoes == ["confirmar", "pronto"]

    # Entregue: a conta (já paga pelo iFood) fecha sozinha.
    r = await client.patch(
        f"/api/painel/pedidos/{pedido.id}", json={"status": "entregue"}, headers=h
    )
    assert r.status_code == 200, r.text
    await db.refresh(sessao)
    assert sessao.status == "fechada"


async def test_cancelado_no_ifood(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, burger = await _ligar(db, client)
    order_id = await fake_novo_pedido(loja.id, json.loads(json.dumps(PEDIDO)))
    await receber_ifood({})
    await fake_evento(loja.id, order_id, "CAN")
    await receber_ifood({})
    reg = await db.scalar(select(PedidoIfood).where(PedidoIfood.ifood_id == order_id))
    assert reg.status_ifood == "CANCELLED"
    pedido = await db.scalar(select(Pedido).where(Pedido.id == reg.pedido_id))
    await db.refresh(pedido)
    assert pedido.status == "cancelado"
    pag = await db.scalar(select(Pagamento).where(Pagamento.sessao_id == pedido.sessao_id))
    await db.refresh(pag)
    assert pag.status == "estornado"


async def test_simular_so_no_modo_teste(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, burger = await _ligar(db, client)
    r = await client.post("/api/admin/ifood/simular", json={"modalidade": "retirada"}, headers=h)
    assert r.status_code == 201, r.text
    await receber_ifood({})
    r = await client.get("/api/admin/ifood/pedidos", headers=h)
    assert len(r.json()) == 1
    r = await client.put("/api/admin/ifood", json={"provedor": "api"}, headers=h)
    assert r.status_code == 422
    r = await client.put(
        "/api/admin/ifood",
        json={"provedor": "api", "merchant_id": "m1", "client_id": "c", "client_secret": "s"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert "client_secret" not in r.json() and r.json()["client_secret_definido"] is True
    r = await client.post("/api/admin/ifood/simular", json={}, headers=h)
    assert r.status_code == 409


async def test_contrato_http_do_ifood() -> None:
    _tokens.clear()
    chamadas: list[tuple[str, str]] = []

    def responder(req: httpx.Request) -> httpx.Response:
        chamadas.append((req.method, req.url.path))
        if req.url.path.endswith("/oauth/token"):
            assert b"grantType=client_credentials" in req.content
            return httpx.Response(200, json={"accessToken": "tk", "expiresIn": 3600})
        assert req.headers["authorization"] == "Bearer tk"
        if req.url.path.endswith("events:polling"):
            assert req.headers["x-polling-merchants"] == "loja-1"
            return httpx.Response(200, json=[{"id": "e1", "code": "PLC", "orderId": "o1"}])
        if req.url.path.endswith("/acknowledgment"):
            assert json.loads(req.content) == [{"id": "e1"}]
            return httpx.Response(202)
        if req.url.path.endswith("/orders/o1"):
            return httpx.Response(200, json={"id": "o1"})
        if req.url.path.endswith("/readyToPickup"):
            return httpx.Response(202)
        return httpx.Response(500)

    api = IfoodApi("loja-1", "cid", "seg", transport=httpx.MockTransport(responder))
    assert (await api.eventos())[0]["orderId"] == "o1"
    await api.confirmar_recebimento(["e1"])
    assert (await api.pedido("o1"))["id"] == "o1"
    await api.acao("o1", "pronto")
    # O token é pedido uma vez só.
    assert [c for c in chamadas if c[1].endswith("/oauth/token")] == [
        ("POST", "/authentication/v1.0/oauth/token")
    ]
    assert ("POST", "/order/v1.0/orders/o1/readyToPickup") in chamadas
    _tokens.clear()


def test_entrega_retirada() -> None:
    assert (
        ifood._entrega({"orderType": "TAKEOUT", "customer": {"name": "Ana"}})["modalidade"]
        == "retirada"
    )
