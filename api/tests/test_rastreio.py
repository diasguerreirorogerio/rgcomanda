"""Rastreio da entrega: link do cliente e link do entregador."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Entrega, MensagemWhatsapp
from tests.fabrica import criar_categoria, criar_produto, dono_logado
from tests.test_entregas import ONLINE, _entregador, _pedido


async def _cenario(client: AsyncClient, db: AsyncSession):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    loja.config = {**loja.config, "whatsapp": {"provedor": "fake"}}
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    await client.put("/api/admin/online", json=ONLINE, headers=h)
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
    return loja, h, burger, token


async def test_cliente_acompanha_o_entregador(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, burger, token = await _cenario(client, db)
    sid = await _pedido(client, token, burger)
    ze = await _entregador(client, h, "José Moto")
    r = await client.post(
        "/api/caixa/entregas", json={"sessao_id": sid, "entregador_id": ze}, headers=h
    )
    assert r.status_code == 201, r.text
    entrega = r.json()
    rastreio = entrega["rastreio_url"].rsplit("/", 1)[1]
    link_entregador = entrega["entregador_url"].rsplit("/", 1)[1]
    assert "/acompanhar/" in entrega["rastreio_url"]

    # O cliente acha o link na própria conta do pedido online.
    sessao = await client.get(
        f"/api/publico/{token}/sessao",
        headers={"X-Sessao": (await _token_sessao(db, sid))},
    )
    assert sessao.json()["rastreio_url"] == entrega["rastreio_url"]

    r = await client.get(f"/api/publico/rastreio/{rastreio}")
    assert r.json()["status"] == "atribuida" and r.json()["entregador"] == "José"
    assert r.json()["posicao"] is None

    visao = (await client.get(f"/api/publico/entregador/{link_entregador}")).json()
    assert visao["endereco"] == "Rua 10, 123" and visao["telefone"] == "62988887777"
    r = await client.post(
        f"/api/publico/entregador/{link_entregador}/posicao", json={"lat": -16.68, "lng": -49.25}
    )
    assert r.status_code == 409 and r.json()["erro"] == "entrega_parada"

    r = await client.post(f"/api/publico/entregador/{link_entregador}/saiu")
    assert r.json()["status"] == "saiu"
    msg = await db.scalar(select(MensagemWhatsapp).where(MensagemWhatsapp.motivo == "rastreio"))
    assert msg is not None and rastreio in msg.texto
    r = await client.post(
        f"/api/publico/entregador/{link_entregador}/posicao",
        json={"lat": "-16.6869123", "lng": "-49.2648", "precisao_m": 15},
    )
    assert r.status_code == 200, r.text
    pos = (await client.get(f"/api/publico/rastreio/{rastreio}")).json()["posicao"]
    assert pos["lat"] == -16.686912 and pos["precisao_m"] == 15

    r = await client.post(f"/api/publico/entregador/{link_entregador}/entregue")
    assert r.json()["status"] == "entregue"
    acompanhado = (await client.get(f"/api/publico/rastreio/{rastreio}")).json()
    assert acompanhado["status"] == "entregue" and acompanhado["posicao"] is None
    e = await db.scalar(select(Entrega).where(Entrega.id == entrega["id"]))
    assert e.lat is None and e.posicao_em is None  # a posição não fica guardada
    r = await client.post(
        f"/api/publico/entregador/{link_entregador}/posicao", json={"lat": 1, "lng": 1}
    )
    assert r.json()["erro"] == "entrega_encerrada"


async def test_trocar_entregador_invalida_o_link_antigo(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, burger, token = await _cenario(client, db)
    sid = await _pedido(client, token, burger)
    ze = await _entregador(client, h, "Zé")
    ana = await _entregador(client, h, "Ana")
    r1 = await client.post(
        "/api/caixa/entregas", json={"sessao_id": sid, "entregador_id": ze}, headers=h
    )
    r2 = await client.post(
        "/api/caixa/entregas", json={"sessao_id": sid, "entregador_id": ana}, headers=h
    )
    antigo = r1.json()["entregador_url"].rsplit("/", 1)[1]
    assert r1.json()["rastreio_url"] == r2.json()["rastreio_url"]
    assert (await client.get(f"/api/publico/entregador/{antigo}")).status_code == 404
    assert (await client.get("/api/publico/rastreio/token-que-nao-existe-123")).status_code == 404


async def _token_sessao(db: AsyncSession, sid: str) -> str:
    from app.models import Sessao

    s = await db.scalar(select(Sessao).where(Sessao.id == sid))
    return s.token_acesso
