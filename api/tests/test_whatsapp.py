"""Aviso por WhatsApp quando o pedido online fica pronto."""

import json

import httpx
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MensagemWhatsapp
from app.services import whatsapp
from app.services.mensageria.whatsapp import EvolutionWhatsapp, enviadas_fake
from app.worker import enviar_whatsapp
from tests.fabrica import chave
from tests.util_melhorias import cenario, pedir

ONLINE = {
    "ativo": True,
    "retirada": True,
    "entrega": True,
    "bairros": [{"nome": "Centro", "taxa": "5.00"}],
    "pedido_minimo": "0",
    "pagamento": "na_entrega",
}
RETIRADA = {"modalidade": "retirada", "nome": "Ana Souza", "telefone": "(62) 99999-1234"}


async def _online(db: AsyncSession, client: AsyncClient, **cfg):  # type: ignore[no-untyped-def]
    loja, h, *_, burger, refri, mesa = await cenario(db, client, **cfg)
    r = await client.put("/api/admin/online", json=ONLINE, headers=h)
    assert r.status_code == 200, r.text
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
    corpo = {"itens": [{"produto_id": str(burger.id), "quantidade": "1"}], "entrega": RETIRADA}
    r = await client.post(f"/api/publico/{token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    pedido = r.json()["pedido"]
    r = await client.post(f"/api/atendente/pedidos/{pedido['id']}/confirmar", headers=h)
    assert r.status_code == 200, r.text
    return loja, h, pedido, mesa, burger


async def _pronto(client: AsyncClient, h: dict, pedido_id: str) -> None:
    r = await client.patch(f"/api/painel/pedidos/{pedido_id}", json={"status": "pronto"}, headers=h)
    assert r.status_code == 200, r.text


async def test_aviso_de_pronto_vai_uma_vez(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, pedido, mesa, burger = await _online(db, client, whatsapp={"provedor": "fake"})
    await _pronto(client, h, pedido["id"])
    # Volta e marca pronto de novo: não repete o aviso.
    await client.patch(
        f"/api/painel/pedidos/{pedido['id']}", json={"status": "em_preparo"}, headers=h
    )
    await _pronto(client, h, pedido["id"])
    msgs = list(await db.scalars(select(MensagemWhatsapp)))
    assert len(msgs) == 1
    assert msgs[0].telefone == "5562999991234"
    assert msgs[0].texto.startswith(f"Olá, Ana! Seu pedido nº {pedido['numero']}")

    assert await enviar_whatsapp({}) == 1
    enviadas = await enviadas_fake(loja.id)
    assert enviadas == [{"numero": "5562999991234", "texto": msgs[0].texto}]
    r = await client.get("/api/admin/whatsapp/mensagens", headers=h)
    assert r.json()[0]["status"] == "enviada"

    # Pedido de mesa não tem telefone: nada na fila.
    p = await pedir(client, mesa, (burger, "1"))
    await _pronto(client, h, p["pedido"]["id"])
    assert len(list(await db.scalars(select(MensagemWhatsapp)))) == 1


async def test_desligado_nao_enfileira(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, pedido, *_ = await _online(db, client)
    await _pronto(client, h, pedido["id"])
    assert list(await db.scalars(select(MensagemWhatsapp))) == []


async def test_evolution_tenta_de_novo(db: AsyncSession, client: AsyncClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    pedidos: list[httpx.Request] = []
    codigos = [500, 201]

    def atender(req: httpx.Request) -> httpx.Response:
        pedidos.append(req)
        return httpx.Response(codigos.pop(0), json={})

    transporte = httpx.MockTransport(atender)
    loja, h, *_ = await cenario(db, client)
    r = await client.put(
        "/api/admin/whatsapp",
        json={"provedor": "evolution", "url": "https://evo.exemplo", "instancia": "loja1"},
        headers=h,
    )
    assert r.json()["erro"] == "config_incompleta"
    r = await client.put(
        "/api/admin/whatsapp",
        json={
            "provedor": "evolution",
            "url": "https://evo.exemplo/",
            "instancia": "loja1",
            "apikey": "chave-secreta",
            "texto_retirada": "Oi {nome}, pedido {numero} pronto! {desconhecido}",
        },
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["apikey_definida"] is True and "chave-secreta" not in r.text

    original = whatsapp.enviador

    def com_transporte(loja):  # type: ignore[no-untyped-def]
        e = original(loja)
        assert isinstance(e, EvolutionWhatsapp)
        e.transport = transporte
        return e

    monkeypatch.setattr(whatsapp, "enviador", com_transporte)
    r = await client.put("/api/admin/online", json=ONLINE, headers=h)
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
    produto_id = (await client.get("/api/admin/produtos", headers=h)).json()[0]["id"]
    corpo = {"itens": [{"produto_id": produto_id, "quantidade": "1"}], "entrega": RETIRADA}
    p = (await client.post(f"/api/publico/{token}/pedidos", json=corpo, headers=chave())).json()
    await client.post(f"/api/atendente/pedidos/{p['pedido']['id']}/confirmar", headers=h)
    await _pronto(client, h, p["pedido"]["id"])

    assert await enviar_whatsapp({}) == 0
    msg = await db.scalar(select(MensagemWhatsapp))
    assert msg.status == "pendente" and msg.tentativas == 1 and "500" in msg.erro
    assert await enviar_whatsapp({}) == 1
    await db.refresh(msg)
    assert msg.status == "enviada"
    req = pedidos[-1]
    assert req.url == "https://evo.exemplo/message/sendText/loja1"
    assert req.headers["apikey"] == "chave-secreta"
    assert json.loads(req.content) == {
        "number": "5562999991234",
        "text": f"Oi Ana, pedido {p['pedido']['numero']} pronto! {{desconhecido}}",
    }
