"""Fase 5: eventos, painel da cozinha, chamados, SSE do cliente e WebSocket da equipe."""

import asyncio
import json
import uuid
from contextlib import asynccontextmanager
from decimal import Decimal

import pytest
from httpx import AsyncClient
from httpx_ws import WebSocketDisconnect, aconnect_ws
from httpx_ws.transport import ASGIWebSocketTransport
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError

from app.db import SessionLocal
from app.models import Chamado, Evento, Pedido, Sessao
from app.services.eventos import assinatura, para_cliente, proxima, visivel_para_equipe
from app.tenancy import ativar_loja
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_loja,
    criar_ponto,
    criar_produto,
    criar_usuario,
    logar,
)


async def _cenario(db, client, perfil="cozinha"):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", setor_preparo="chapa")
    suco = await criar_produto(db, loja, cat, "Suco", preco=Decimal("8"), setor_preparo="bar")
    lata = await criar_produto(db, loja, cat, "Lata", preco=Decimal("6"), setor_preparo="nenhum")
    mesa = await criar_ponto(db, loja, "Mesa 01")
    u = await criar_usuario(db, loja, perfil)
    h = await logar(client, loja, u)
    return loja, mesa, {"burger": burger, "suco": suco, "lata": lata}, h


async def _pedir(client, ponto, *produtos, headers=None):  # type: ignore[no-untyped-def]
    r = await client.post(
        f"/api/publico/{ponto.qr_token}/pedidos",
        json={"itens": [{"produto_id": str(p.id)} for p in produtos]},
        headers={**chave(), **(headers or {})},
    )
    assert r.status_code == 201, r.text
    return r.json()


# --- Filtros -------------------------------------------------------------------------


def test_filtro_da_cozinha():
    ped = {"tipo": "pedido.criado", "status": "recebido"}
    assert visivel_para_equipe("cozinha", ped)
    assert not visivel_para_equipe("cozinha", {**ped, "status": "aguardando_confirmacao"})
    assert not visivel_para_equipe("cozinha", {"tipo": "chamado.criado"})
    assert visivel_para_equipe("atendente", {"tipo": "chamado.criado"})
    assert visivel_para_equipe("caixa", {**ped, "status": "aguardando_confirmacao"})


def test_filtro_do_cliente():
    ponto, sessao = uuid.uuid4(), uuid.uuid4()
    ev = {
        "tipo": "pedido.atualizado",
        "pedido_id": "p",
        "sessao_id": str(sessao),
        "ponto_id": str(ponto),
        "status": "pronto",
        "numero": 3,
        "ts": "x",
    }
    assert para_cliente(ev, ponto, "mesa", None) == {
        "tipo": "pedido.atualizado",
        "pedido_id": "p",
        "numero": 3,
        "status": "pronto",
    }
    assert para_cliente(ev, uuid.uuid4(), "mesa", None) is None  # outra mesa
    assert para_cliente(ev, ponto, "balcao", None) is None  # balcão sem sessão
    assert para_cliente(ev, ponto, "balcao", uuid.uuid4()) is None  # outro cliente
    assert para_cliente(ev, ponto, "balcao", sessao) is not None


# --- Publicação e auditoria ----------------------------------------------------------


async def test_pedido_publica_e_registra_evento(client: AsyncClient, db):
    loja, mesa, p, _ = await _cenario(db, client)
    async with assinatura(loja.id) as ps:
        r = await _pedir(client, mesa, p["burger"])
        ev = None
        for _ in range(20):
            ev = await proxima(ps, 0.1)
            if ev:
                break
    assert ev["tipo"] == "pedido.criado"
    assert ev["pedido_id"] == r["pedido"]["id"] and ev["ponto_id"] == str(mesa.id)
    assert ev["status"] == "recebido" and ev["numero"] == 1
    evento = await db.scalar(select(Evento).where(Evento.tipo == "pedido.criado"))
    assert str(evento.ref_id) == r["pedido"]["id"] and evento.dados["origem"] == "qr"


async def test_evento_e_append_only_para_a_api(db):
    loja = await criar_loja(db)
    db.add(Evento(loja_id=loja.id, tipo="teste"))
    await db.commit()
    async with SessionLocal() as s:
        await ativar_loja(s, loja.id)
        assert await s.scalar(select(func.count()).select_from(Evento)) == 1
        with pytest.raises(DBAPIError, match="permission denied"):
            await s.execute(update(Evento).values(tipo="alterado"))
        await s.rollback()
        with pytest.raises(DBAPIError, match="permission denied"):
            await s.execute(text("DELETE FROM evento"))


# --- Painel --------------------------------------------------------------------------


async def test_painel_lista_por_setor(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client)
    await _pedir(client, mesa, p["burger"], p["suco"], p["lata"])
    await _pedir(client, mesa, p["lata"])  # só bebida pronta: não vai ao painel

    r = await client.get("/api/painel/pedidos", headers=h)
    assert r.status_code == 200
    c = r.json()
    assert (c["alerta_amarelo_min"], c["alerta_vermelho_min"]) == (10, 20)
    (ped,) = c["pedidos"]
    assert ped["numero"] == 1 and ped["ponto"]["identificador"] == "Mesa 01"
    assert [i["nome"] for i in ped["itens"]] == ["Burger", "Suco"]
    assert ped["setores"] == ["bar", "chapa"]

    bar = (await client.get("/api/painel/pedidos?setor=bar", headers=h)).json()["pedidos"]
    assert [i["nome"] for i in bar[0]["itens"]] == ["Suco"]
    cozinha = (await client.get("/api/painel/pedidos?setor=cozinha", headers=h)).json()
    assert cozinha["pedidos"] == []


async def test_painel_nao_mostra_aguardando_confirmacao(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client)
    loja.config = {**loja.config, "exigir_confirmacao_primeiro_pedido": True}
    await db.commit()
    await _pedir(client, mesa, p["burger"])
    assert (await client.get("/api/painel/pedidos", headers=h)).json()["pedidos"] == []


async def test_painel_avanca_status_com_marcos(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client)
    pid = (await _pedir(client, mesa, p["burger"]))["pedido"]["id"]
    url = f"/api/painel/pedidos/{pid}"

    r = await client.patch(url, json={"status": "em_preparo"}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == "em_preparo"
    assert r.json()["preparo_em"] is not None
    r = await client.patch(url, json={"status": "pronto"}, headers=h)
    assert r.json()["pronto_em"] is not None
    # desfazer o toque errado
    r = await client.patch(url, json={"status": "em_preparo"}, headers=h)
    assert r.json()["pronto_em"] is None and r.json()["preparo_em"] is not None
    await client.patch(url, json={"status": "pronto"}, headers=h)

    # cozinha não entrega; transição inválida é recusada
    r = await client.patch(url, json={"status": "entregue"}, headers=h)
    assert r.status_code == 403
    r = await client.patch(url, json={"status": "recebido"}, headers=h)
    assert r.status_code == 409 and r.json()["erro"] == "transicao_invalida"

    tipos = list(
        await db.scalars(
            select(Evento.dados).where(Evento.tipo == "pedido.status").order_by(Evento.criado_em)
        )
    )
    assert [(d["de"], d["para"]) for d in tipos] == [
        ("recebido", "em_preparo"),
        ("em_preparo", "pronto"),
        ("pronto", "em_preparo"),
        ("em_preparo", "pronto"),
    ]


async def test_atendente_entrega_e_some_do_painel(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client, perfil="atendente")
    pid = (await _pedir(client, mesa, p["burger"]))["pedido"]["id"]
    url = f"/api/painel/pedidos/{pid}"
    assert (await client.patch(url, json={"status": "pronto"}, headers=h)).status_code == 200
    r = await client.patch(url, json={"status": "entregue"}, headers=h)
    assert r.status_code == 200
    pedido = await db.get(Pedido, uuid.UUID(pid))
    await db.refresh(pedido)
    assert pedido.entregue_em is not None
    assert (await client.get("/api/painel/pedidos", headers=h)).json()["pedidos"] == []


async def test_painel_isolado_e_restrito(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client)
    pid = (await _pedir(client, mesa, p["burger"]))["pedido"]["id"]
    _, _, _, h_outra = await _cenario(db, client)
    assert (await client.get("/api/painel/pedidos", headers=h_outra)).json()["pedidos"] == []
    r = await client.patch(f"/api/painel/pedidos/{pid}", json={"status": "pronto"}, headers=h_outra)
    assert r.status_code == 404
    assert (await client.get("/api/painel/pedidos")).status_code == 401


# --- Chamados ------------------------------------------------------------------------


async def test_chamar_garcom_abre_mesa_e_nao_duplica(client: AsyncClient, db):
    loja, mesa, p, _ = await _cenario(db, client)
    h_at = await logar(client, loja, await criar_usuario(db, loja, "atendente"))
    url = f"/api/publico/{mesa.qr_token}/chamados"
    r1 = await client.post(url, json={"tipo": "garcom"})
    r2 = await client.post(url, json={"tipo": "garcom"})
    assert (r1.status_code, r2.status_code) == (201, 200)
    assert r1.json()["chamado"]["id"] == r2.json()["chamado"]["id"]
    assert r1.json()["sessao"]["chamados"] == ["garcom"]
    assert await db.scalar(select(func.count()).select_from(Sessao)) == 1

    lista = (await client.get("/api/atendente/chamados", headers=h_at)).json()
    assert [(c["tipo"], c["ponto"]["identificador"]) for c in lista] == [("garcom", "Mesa 01")]
    r = await client.patch(
        f"/api/atendente/chamados/{lista[0]['id']}", json={"status": "atendido"}, headers=h_at
    )
    assert r.status_code == 200 and r.json()["atendido_em"]
    assert (await client.get("/api/atendente/chamados", headers=h_at)).json() == []
    assert (await client.get(f"/api/publico/{mesa.qr_token}/sessao")).json()["chamados"] == []
    # depois de atendido, pode chamar de novo
    assert (await client.post(url, json={"tipo": "garcom"})).status_code == 201


async def test_pedir_a_conta(client: AsyncClient, db):
    loja, mesa, p, _ = await _cenario(db, client)
    url = f"/api/publico/{mesa.qr_token}/chamados"
    r = await client.post(url, json={"tipo": "conta"})
    assert r.status_code == 409 and r.json()["erro"] == "sessao_nao_encontrada"
    await client.post(url, json={"tipo": "garcom"})
    r = await client.post(url, json={"tipo": "conta"})
    assert r.status_code == 409 and r.json()["erro"] == "sessao_sem_consumo"

    await _pedir(client, mesa, p["burger"])
    r = await client.post(url, json={"tipo": "conta"})
    assert r.status_code == 201
    s = r.json()["sessao"]
    assert s["status"] == "conta_solicitada" and s["chamados"] == ["conta", "garcom"]
    # a mesa continua a mesma sessão (ainda pode pedir)
    r = await _pedir(client, mesa, p["suco"])
    assert r["sessao"]["id"] == s["id"]
    r = await client.post(url, json={"tipo": "xyz"})
    assert r.status_code == 422


async def test_chamado_no_balcao_exige_a_sessao_do_aparelho(client: AsyncClient, db):
    loja, _, p, _ = await _cenario(db, client)
    balcao = await criar_ponto(db, loja, "Balcão", tipo="balcao")
    url = f"/api/publico/{balcao.qr_token}/chamados"
    assert (await client.post(url, json={"tipo": "garcom"})).status_code == 409
    token = (await _pedir(client, balcao, p["burger"]))["sessao_token"]
    r = await client.post(url, json={"tipo": "garcom"}, headers={"X-Sessao": token})
    assert r.status_code == 201


async def test_atendente_isolado_e_cozinha_sem_acesso(client: AsyncClient, db):
    loja, mesa, p, h_cozinha = await _cenario(db, client)
    await client.post(f"/api/publico/{mesa.qr_token}/chamados", json={"tipo": "garcom"})
    cid = await db.scalar(select(Chamado.id))
    assert (await client.get("/api/atendente/chamados", headers=h_cozinha)).status_code == 403
    outra = await criar_loja(db)
    h_outra = await logar(client, outra, await criar_usuario(db, outra, "atendente"))
    assert (await client.get("/api/atendente/chamados", headers=h_outra)).json() == []
    r = await client.patch(
        f"/api/atendente/chamados/{cid}", json={"status": "atendido"}, headers=h_outra
    )
    assert r.status_code == 404


# --- SSE do cliente ------------------------------------------------------------------


async def test_sse_do_cliente(client: AsyncClient, db, monkeypatch):
    from app.routers import publico

    loja, mesa, p, h = await _cenario(db, client)
    outra_mesa = await criar_ponto(db, loja, "Mesa 02")
    monkeypatch.setattr(publico, "SSE_DURACAO_MAX_S", 1.5)

    async def movimentar() -> None:
        await asyncio.sleep(0.4)
        await _pedir(client, outra_mesa, p["burger"])  # não deve aparecer
        r = await _pedir(client, mesa, p["burger"])
        await client.patch(
            f"/api/painel/pedidos/{r['pedido']['id']}", json={"status": "pronto"}, headers=h
        )

    tarefa = asyncio.create_task(movimentar())
    r = await client.get(f"/api/publico/{mesa.qr_token}/eventos")
    await tarefa
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    blocos = [b for b in r.text.split("\n\n") if b.startswith("event:")]
    eventos = [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in blocos]
    assert [e for e, _ in eventos] == ["ola", "pedido", "pedido"]
    assert [d.get("status") for _, d in eventos[1:]] == ["recebido", "pronto"]
    assert all("sessao_id" not in d and "ponto_id" not in d for _, d in eventos)


async def test_sse_qr_invalido(client: AsyncClient, db):
    r = await client.get("/api/publico/naoexiste1234567890abc/eventos")
    assert r.status_code == 404


# --- WebSocket da equipe -------------------------------------------------------------


@asynccontextmanager
async def _ws(ticket: str):  # type: ignore[no-untyped-def]
    """Abre o WebSocket na mesma task do teste (o transporte usa um task group)."""
    from app.main import app

    async with AsyncClient(transport=ASGIWebSocketTransport(app), base_url="http://test") as c:
        async with aconnect_ws(f"http://test/api/ws?ticket={ticket}", c) as ws:
            yield ws


async def _ticket(client: AsyncClient, h: dict[str, str]) -> str:
    r = await client.post("/api/ws/ticket", headers=h)
    assert r.status_code == 200
    return r.json()["ticket"]


async def _receber(ws, tipo: str, tentativas: int = 30):  # type: ignore[no-untyped-def]
    for _ in range(tentativas):
        try:
            msg = await ws.receive_json(timeout=0.2)
        except TimeoutError:
            continue
        if msg["tipo"] == tipo:
            return msg
    return None


async def test_ws_atendente_recebe_pedidos_e_chamados(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client, perfil="atendente")
    async with _ws(await _ticket(client, h)) as ws:
        ola = await ws.receive_json(timeout=2)
        assert ola == {"tipo": "conectado", "perfil": "atendente"}
        r = await _pedir(client, mesa, p["burger"])
        msg = await _receber(ws, "pedido.criado")
        assert msg["pedido_id"] == r["pedido"]["id"]
        await client.post(f"/api/publico/{mesa.qr_token}/chamados", json={"tipo": "garcom"})
        msg = await _receber(ws, "chamado.criado")
        assert msg["chamado"] == "garcom" and msg["identificador"] == "Mesa 01"


async def test_ws_cozinha_so_recebe_pedidos_em_producao(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client, perfil="cozinha")
    outra = await criar_loja(db)
    mesa_outra = await criar_ponto(db, outra)
    prod_outra = await criar_produto(db, outra, await criar_categoria(db, outra))
    async with _ws(await _ticket(client, h)) as ws:
        await ws.receive_json(timeout=2)
        await client.post(f"/api/publico/{mesa.qr_token}/chamados", json={"tipo": "garcom"})
        await _pedir(client, mesa_outra, prod_outra)  # outra loja
        r = await _pedir(client, mesa, p["burger"])
        msg = await _receber(ws, "pedido.criado")
        # o primeiro aviso que chega é o pedido desta loja: chamado e outra loja ficaram de fora
        assert msg is not None and msg["pedido_id"] == r["pedido"]["id"]


async def test_ws_ticket_invalido_fecha_com_4401():
    async with _ws("lixo") as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            await ws.receive_json(timeout=2)
    assert e.value.code == 4401


async def test_ws_ticket_vale_uma_vez(client: AsyncClient, db):
    *_, h = await _cenario(db, client, perfil="atendente")
    ticket = await _ticket(client, h)
    async with _ws(ticket) as ws:
        assert (await ws.receive_json(timeout=2))["tipo"] == "conectado"
    async with _ws(ticket) as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            await ws.receive_json(timeout=2)
    assert e.value.code == 4401


async def test_ws_ticket_exige_login(client: AsyncClient):
    assert (await client.post("/api/ws/ticket")).status_code == 401


async def test_salao_entrega_direto_sem_passar_por_pronto(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client, "atendente")
    pid = (await _pedir(client, mesa, p["burger"]))["pedido"]["id"]
    r = await client.patch(f"/api/painel/pedidos/{pid}", json={"status": "entregue"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "entregue"
    assert r.json()["pronto_em"] is None  # não entra no tempo de preparo


async def test_cozinha_nao_entrega_nem_direto(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client)
    pid = (await _pedir(client, mesa, p["burger"]))["pedido"]["id"]
    r = await client.patch(f"/api/painel/pedidos/{pid}", json={"status": "entregue"}, headers=h)
    assert r.status_code == 403


async def test_sem_preparo_ja_entregue(client: AsyncClient, db):
    loja, mesa, p, h = await _cenario(db, client)
    ped = (await _pedir(client, mesa, p["lata"]))["pedido"]
    assert ped["status"] == "pronto"  # padrão: o salão leva
    loja.config = {**loja.config, "sem_preparo_ja_entregue": True}
    await db.commit()
    ped = (await _pedir(client, mesa, p["lata"]))["pedido"]
    assert ped["status"] == "entregue"
    # Com algo a preparar, vai para a cozinha normalmente.
    ped = (await _pedir(client, mesa, p["lata"], p["burger"]))["pedido"]
    assert ped["status"] == "recebido"
