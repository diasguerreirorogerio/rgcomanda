"""Cartão online: configuração, pedido online pago no cartão, conta da mesa,
webhook, conciliação, estorno e o adaptador do Mercado Pago (com HTTP falso)."""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.models import Pagamento, Pedido, Sessao
from app.services.pagamento.base import ErroPsp
from app.services.pagamento.cartao import FakeCartaoProvider
from app.services.pagamento.mercadopago import MercadoPagoProvider
from tests.fabrica import chave, criar_categoria, criar_produto, criar_usuario, dono_logado, logar
from tests.util_melhorias import cenario, pedir

ONLINE = {
    "ativo": True,
    "retirada": True,
    "entrega": False,
    "bairros": [],
    "pedido_minimo": "0",
    "pagamento": "pix",
    "cartao": True,
}
RETIRADA = {"modalidade": "retirada", "nome": "Ana Souza", "telefone": "62999991234"}


async def _ligar_cartao(client: AsyncClient, h: dict[str, str]) -> None:
    r = await client.put("/api/admin/cartao", json={"ativo": True, "psp": "fake"}, headers=h)
    assert r.status_code == 200 and r.json()["pronto"] is True, r.text


async def test_config_do_cartao(client: AsyncClient, db: AsyncSession) -> None:
    loja, h = await dono_logado(client, db)
    r = await client.get("/api/admin/cartao", headers=h)
    assert r.json()["ativo"] is False and r.json()["pronto"] is False
    r = await client.put("/api/admin/cartao", json={"ativo": True, "psp": "mercadopago"}, headers=h)
    assert r.status_code == 422 and r.json()["erro"] == "config_incompleta"
    r = await client.put(
        "/api/admin/cartao",
        json={
            "ativo": True,
            "psp": "mercadopago",
            "credenciais": {"access_token": "APP_USR-123", "segredo_webhook": "s"},
        },
        headers=h,
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["credenciais"] == {"access_token": True, "segredo_webhook": True}
    assert "APP_USR" not in json.dumps(corpo)
    assert corpo["url_webhook"].endswith(f"/api/webhooks/cartao/mercadopago/{loja.slug}")
    # Salvar sem reenviar o token mantém o gravado.
    r = await client.put("/api/admin/cartao", json={"ativo": True, "psp": "mercadopago"}, headers=h)
    assert r.status_code == 200 and r.json()["credenciais"]["access_token"] is True

    atendente = await criar_usuario(db, loja, "atendente")
    ha = await logar(client, loja, atendente)
    assert (await client.get("/api/admin/cartao", headers=ha)).status_code == 403


async def test_pedido_online_pago_no_cartao(client: AsyncClient, db: AsyncSession) -> None:
    loja, h = await dono_logado(client, db)
    loja.config = {**loja.config, "taxa_servico_pct": "0"}
    await db.commit()
    burger = await criar_produto(
        db, loja, await criar_categoria(db, loja), "Burger", preco=Decimal("20.00")
    )
    await _ligar_cartao(client, h)
    r = await client.put("/api/admin/online", json=ONLINE, headers=h)
    assert r.status_code == 200 and r.json()["cartao_ativo"] is True, r.text
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
    info = (await client.get(f"/api/publico/{token}")).json()["loja"]["online"]
    assert info["aceita_cartao"] is True and info["aceita_pix"] is False

    corpo = {"itens": [{"produto_id": str(burger.id), "quantidade": "1"}], "entrega": RETIRADA}
    r = await client.post(f"/api/publico/{token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    pedido, hs = r.json()["pedido"], {"X-Sessao": r.json()["sessao_token"]}
    assert pedido["status"] == "aguardando_pagamento"

    url = f"/api/publico/{token}/pagamentos/cartao"
    r = await client.post(url, json={"pedido_id": pedido["id"]}, headers=hs)
    assert r.status_code == 201, r.text
    pag = r.json()
    assert pag["valor"] == "20.00" and pag["status"] == "pendente"
    assert pag["checkout_url"].endswith(f"/p/{loja.slug}?pagamento={pag['id']}")
    # Toque duplo: o mesmo checkout.
    assert (await client.post(url, json={"pedido_id": pedido["id"]}, headers=hs)).json()[
        "id"
    ] == pag["id"]

    ref = (await db.get(Pagamento, pag["id"])).txid
    # Notificação antes de pagar não confirma nada.
    await client.post(f"/api/webhooks/cartao/fake/{loja.slug}", json={"referencias": [ref]})
    r = await client.get(f"/api/publico/{token}/pagamentos/{pag['id']}", headers=hs)
    assert r.json()["status"] == "pendente"

    await FakeCartaoProvider().simular(ref)
    r = await client.post(f"/api/webhooks/cartao/fake/{loja.slug}", json={"referencias": [ref]})
    assert r.status_code == 200 and r.json()["recebidos"] == 1
    r = await client.get(f"/api/publico/{token}/pagamentos/{pag['id']}", headers=hs)
    assert r.json()["status"] == "pago" and r.json()["checkout_url"] is None
    p = await db.get(Pedido, pedido["id"])
    await db.refresh(p)
    assert p.status == "recebido"
    s = await db.get(Sessao, p.sessao_id)
    await db.refresh(s)
    assert s.total_pago == Decimal("20.00")

    # Webhook de provedor diferente do configurado: não existe.
    r = await client.post(f"/api/webhooks/cartao/mercadopago/{loja.slug}", json={})
    assert r.status_code == 404


async def test_sem_cartao_e_sem_pix_espera_o_aceite(client: AsyncClient, db: AsyncSession) -> None:
    loja, h = await dono_logado(client, db)
    burger = await criar_produto(
        db, loja, await criar_categoria(db, loja), "Burger", preco=Decimal("20.00")
    )
    await client.put("/api/admin/online", json=ONLINE, headers=h)  # cartão da loja desligado
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
    corpo = {"itens": [{"produto_id": str(burger.id), "quantidade": "1"}], "entrega": RETIRADA}
    r = await client.post(f"/api/publico/{token}/pedidos", json=corpo, headers=chave())
    assert r.json()["pedido"]["status"] == "aguardando_confirmacao"
    r = await client.post(
        f"/api/publico/{token}/pagamentos/cartao",
        json={},
        headers={"X-Sessao": r.json()["sessao_token"]},
    )
    assert r.status_code == 409 and r.json()["erro"] == "cartao_desligado"


async def test_conta_da_mesa_conciliacao_e_estorno(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0")
    dono = await criar_usuario(db, loja, "dono")
    await _ligar_cartao(client, await logar(client, loja, dono))
    await pedir(client, mesa, (burger, "2"))
    url = f"/api/publico/{mesa.qr_token}/pagamentos/cartao"
    r = await client.post(url, json={"valor": "50.00"}, headers=chave())
    assert r.json()["erro"] == "valor_maior_que_pendente"

    recusado = (await client.post(url, json={"valor": "15.00"}, headers=chave())).json()
    assert f"/m/{mesa.qr_token}?pagamento=" in recusado["checkout_url"]
    pag_r = await db.get(Pagamento, recusado["id"])
    await FakeCartaoProvider().simular(pag_r.txid, aprovar=False)

    # Outro valor: o checkout anterior expira, e o cliente não paga duas vezes.
    novo = (await client.post(url, json={}, headers=chave())).json()
    assert novo["valor"] == "40.00" and novo["id"] != recusado["id"]
    await db.refresh(pag_r)
    assert pag_r.status == "expirado"

    pag = await db.get(Pagamento, novo["id"])
    await FakeCartaoProvider().simular(pag.txid)
    from app.worker import conciliar_cartao

    r = await conciliar_cartao({})
    assert r["pagos"] == 1
    await db.refresh(pag)
    assert pag.status == "pago"
    assert (await conciliar_cartao({}))["pagos"] == 0

    s = await db.get(Sessao, pag.sessao_id)
    await db.refresh(s)
    assert s.total_pago == Decimal("40.00")

    r = await client.post(
        f"/api/caixa/pagamentos/{pag.id}/estornar", json={"motivo": "Cobrança errada"}, headers=h
    )
    assert r.status_code == 200, r.text
    assert (await FakeCartaoProvider()._estado(pag.txid))["status"] == "devolvida"


async def test_checkout_pendente_vence(client: AsyncClient, db: AsyncSession) -> None:
    loja, _, _, _, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0")
    dono = await criar_usuario(db, loja, "dono")
    await _ligar_cartao(client, await logar(client, loja, dono))
    await pedir(client, mesa, (burger, "1"))
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/pagamentos/cartao", json={}, headers=chave()
    )
    pag = await db.get(Pagamento, r.json()["id"])
    pag.expira_em = datetime.now(UTC) - timedelta(minutes=10)
    await db.commit()
    from app.worker import conciliar_cartao

    assert (await conciliar_cartao({}))["expirados"] == 1
    await db.refresh(pag)
    assert pag.status == "expirado"
    # Pagou no último minuto: a conciliação ainda acha e confirma.
    await FakeCartaoProvider().simular(pag.txid)
    assert (await conciliar_cartao({}))["pagos"] == 1


# --- Mercado Pago (HTTP de mentira) ---------------------------------------------------------


def _mp(chamadas: list[httpx.Request], segredo: str = "") -> MercadoPagoProvider:
    def responder(req: httpx.Request) -> httpx.Response:
        chamadas.append(req)
        assert req.headers["Authorization"] == "Bearer TOKEN"
        if req.url.path == "/checkout/preferences":
            return httpx.Response(201, json={"id": "pref-1", "init_point": "https://mp/pagar"})
        if req.url.path == "/v1/payments/search":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {"id": 2, "status": "rejected"},
                        {
                            "id": 1,
                            "status": "approved",
                            "transaction_amount": 28.5,
                            "date_approved": "2026-12-18T10:00:00.000-03:00",
                        },
                    ]
                },
            )
        if req.url.path == "/v1/payments/1":
            return httpx.Response(200, json={"id": 1, "external_reference": "REF123"})
        if req.url.path == "/v1/payments/1/refunds":
            return httpx.Response(201, json={"id": 9})
        return httpx.Response(404, json={"message": "nao achei"})

    return MercadoPagoProvider(
        {"access_token": "TOKEN", "segredo_webhook": segredo},
        transport=httpx.MockTransport(responder),
    )


def _request(query: str, headers: dict[str, str]) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/",
            "query_string": query.encode(),
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        }
    )


async def test_mercadopago_checkout_consulta_e_estorno() -> None:
    chamadas: list[httpx.Request] = []
    mp = _mp(chamadas)
    c = await mp.criar_checkout(
        valor=Decimal("28.50"),
        referencia="REF123",
        descricao="Loja - Pedido 001",
        expira_s=1800,
        url_retorno="https://app/p/loja?pagamento=1",
        url_notificacao="https://app/api/webhooks/cartao/mercadopago/loja",
    )
    assert c.url == "https://mp/pagar"
    corpo = json.loads(chamadas[0].content)
    assert corpo["external_reference"] == "REF123"
    assert corpo["items"][0]["unit_price"] == 28.5
    assert {"id": "bank_transfer"} in corpo["payment_methods"]["excluded_payment_types"]

    consulta = await mp.consultar("REF123")
    assert consulta.status == "paga" and consulta.valor_pago == Decimal("28.5")
    assert consulta.pago_em is not None and consulta.pago_em.tzinfo is not None

    await mp.estornar("REF123", Decimal("28.50"))
    assert chamadas[-1].url.path == "/v1/payments/1/refunds"
    assert chamadas[-1].headers["X-Idempotency-Key"] == "estorno-REF123"


async def test_mercadopago_webhook_assinado() -> None:
    mp = _mp([], segredo="SEGREDO")
    ts, rid = "1734500000", "req-1"
    manifesto = f"id:1;request-id:{rid};ts:{ts};"
    v1 = hmac.new(b"SEGREDO", manifesto.encode(), hashlib.sha256).hexdigest()
    ok = _request(
        "data.id=1&type=payment", {"x-signature": f"ts={ts},v1={v1}", "x-request-id": rid}
    )
    assert await mp.validar_webhook(ok, b"") == ["REF123"]

    ruim = _request(
        "data.id=1&type=payment", {"x-signature": f"ts={ts},v1=00", "x-request-id": rid}
    )
    with pytest.raises(ErroPsp):
        await mp.validar_webhook(ruim, b"")
    # Outros tipos de aviso (ex.: merchant_order) são ignorados.
    assert await mp.validar_webhook(_request("id=5&topic=merchant_order", {}), b"") == []
