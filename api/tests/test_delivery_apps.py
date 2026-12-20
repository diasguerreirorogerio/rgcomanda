"""Pedidos do Rappi, 99Food e aiqfome (apps de teste e contrato HTTP suposto)."""

import json

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Loja, Pagamento, Pedido, PedidoApp, PontoAtendimento
from app.services import delivery_apps
from app.services.mensageria.delivery import ApiDelivery, _tokens, fake_acoes
from app.worker import receber_delivery
from tests.util_melhorias import cenario


async def _ligar(db: AsyncSession, client: AsyncClient, app: str):  # type: ignore[no-untyped-def]
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    burger.codigo = "BRG"
    await db.commit()
    r = await client.put(f"/api/admin/delivery/{app}", json={"provedor": "fake"}, headers=h)
    assert r.status_code == 200, r.text
    return loja, h, burger


@pytest.mark.parametrize(
    "app,nome", [("rappi", "Rappi"), ("99food", "99Food"), ("aiqfome", "aiqfome")]
)
async def test_pedido_do_app_chega_na_cozinha(
    db: AsyncSession, client: AsyncClient, app: str, nome: str
) -> None:
    loja, h, burger = await _ligar(db, client, app)
    r = await client.post(f"/api/admin/delivery/{app}/simular", json={}, headers=h)
    assert r.status_code == 201, r.text
    assert await receber_delivery({}) == 1

    registro = await db.scalar(select(PedidoApp).where(PedidoApp.loja_id == loja.id))
    assert registro.app == app and registro.acao_pendente is None  # confirmado no app
    assert registro.status_app == "confirmado"
    pedido = await db.scalar(select(Pedido).where(Pedido.id == registro.pedido_id))
    assert pedido.origem == app and pedido.status == "recebido"
    ponto = await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.loja_id == loja.id, PontoAtendimento.tipo == "delivery"
        )
    )
    assert ponto.identificador == nome
    pag = await db.scalar(select(Pagamento).where(Pagamento.sessao_id == pedido.sessao_id))
    assert pag.metodo == "app_delivery" and pag.valor == pedido.total + 6  # taxa de entrega
    acoes = await fake_acoes(app, loja.id)
    assert acoes == [{"pedido": registro.externo_id, "acao": "confirmar"}]

    # A cozinha marca pronto: o app é avisado na rodada seguinte.
    for status in ("em_preparo", "pronto"):
        r = await client.patch(
            f"/api/painel/pedidos/{pedido.id}", json={"status": status}, headers=h
        )
        assert r.status_code == 200, r.text
    await receber_delivery({})
    assert (await fake_acoes(app, loja.id))[-1]["acao"] == "pronto"

    lista = (await client.get("/api/admin/delivery/pedidos", headers=h)).json()
    assert lista[0]["app_nome"] == nome and lista[0]["numero"] == pedido.numero
    rel = (await client.get("/api/admin/relatorios", headers=h)).json()
    assert {"origem": app, "nome": nome, "pedidos": 1}.items() <= next(
        o for o in rel["origem"] if o["origem"] == app
    ).items()


async def test_pedido_repetido_nao_duplica(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, burger = await _ligar(db, client, "aiqfome")
    loja = await db.get(Loja, loja.id)
    bruto = delivery_apps.exemplo("aiqfome", [burger], "retirada")
    a = await delivery_apps.registrar_pedido(db, loja, "aiqfome", bruto)
    b = await delivery_apps.registrar_pedido(db, loja, "aiqfome", bruto)
    assert a.id == b.id
    pedido = await db.scalar(select(Pedido).where(Pedido.id == a.pedido_id))
    assert pedido.total == burger.preco


async def test_simular_so_no_modo_teste_e_app_desconhecido(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, *_ = await cenario(db, client)
    r = await client.post("/api/admin/delivery/rappi/simular", json={}, headers=h)
    assert r.json()["erro"] == "app_nao_teste"
    r = await client.put("/api/admin/delivery/uber", json={"provedor": "fake"}, headers=h)
    assert r.status_code == 404
    r = await client.put("/api/admin/delivery/rappi", json={"provedor": "api"}, headers=h)
    assert r.json()["erro"] == "config_incompleta"
    lista = (await client.get("/api/admin/delivery", headers=h)).json()
    assert [x["app"] for x in lista] == ["rappi", "99food", "aiqfome"]


def test_normaliza_formato_de_cada_app() -> None:
    rappi = delivery_apps.normalizar(
        "rappi",
        {
            "order_detail": {
                "order_id": "123456789",
                "delivery_method": "pickup",
                "items": [
                    {
                        "sku": "BRG",
                        "name": "Burger",
                        "quantity": 2,
                        "unit_price_without_discount": 20,
                        "subitems": [{"name": "Bacon", "quantity": 1, "unit_price": 3}],
                    }
                ],
                "totals": {"charges": {"shipping": 0}, "total_discounts": 2, "total_order": 41},
            },
            "customer": {"first_name": "Ana", "last_name": "Lima"},
        },
    )
    assert rappi["modalidade"] == "retirada" and rappi["cliente"]["nome"] == "Ana Lima"
    assert rappi["itens"][0]["opcoes"][0]["nome"] == "Bacon" and str(rappi["desconto"]) == "2.00"
    assert rappi["codigo"] == "456789"


async def test_contrato_http_suposto() -> None:
    _tokens.clear()
    chamadas: list[tuple[str, str]] = []

    def responder(req: httpx.Request) -> httpx.Response:
        chamadas.append(
            (req.method, req.url.path + (f"?{req.url.query.decode()}" if req.url.query else ""))
        )
        if req.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "tk", "expires_in": 3600})
        assert req.headers["Authorization"] == "Bearer tk"
        if req.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "A1"}]})
        return httpx.Response(200, json={})

    api = ApiDelivery("aiqfome", "LOJA9", "cid", "seg", transport=httpx.MockTransport(responder))
    assert await api.pedidos_novos() == [{"id": "A1"}]
    await api.acao("A1", "pronto")
    assert chamadas == [
        ("POST", "/oauth/token"),
        ("GET", "/api/v2/orders?store_id=LOJA9&status=new"),
        ("POST", "/api/v2/orders/A1/ready"),
    ]
    recusa = ApiDelivery(
        "rappi", "S1", "c2", "s", transport=httpx.MockTransport(lambda r: httpx.Response(403))
    )
    with pytest.raises(delivery_apps.ErroDelivery):
        await recusa.pedidos_novos()
    assert json.dumps(chamadas)  # sem segredos na URL
