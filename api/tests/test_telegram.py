"""Consulta pelo Telegram: só leitura, só para os chats autorizados."""

import json
from datetime import timedelta

import httpx
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Loja
from app.services import telegram
from app.services.mensageria.telegram import TelegramApi, fake_mensagem, fake_respostas
from app.worker import responder_telegram
from tests.fabrica import hoje_na_loja
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir

DONO = 555001


async def _ligado(db: AsyncSession, client: AsyncClient):  # type: ignore[no-untyped-def]
    loja, h, u, cat, burger, refri, mesa = await cenario(db, client, perfil="dono")
    r = await client.put(
        "/api/admin/telegram", json={"provedor": "fake", "autorizados": [DONO]}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "provedor": "fake",
        "autorizados": [DONO],
        "avisar_validade": True,
        "token_definido": False,
    }
    return loja, h, burger, mesa


async def test_dono_pergunta_vendas_caixa_e_estoque(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, burger, mesa = await _ligado(db, client)
    p = await pedir(client, mesa, (burger, 2))
    await abrir_turno(client, h)
    await pagar_e_fechar(client, h, p["sessao"]["id"])

    for texto in ("/vendas", "/caixa", "/estoque", "oi"):
        await fake_mensagem(loja.id, DONO, texto)
    assert await responder_telegram({}) == 4
    respostas = [r["texto"] for r in await fake_respostas(loja.id)]
    assert "Pedidos: 1 · R$ 40,00" in respostas[0]
    assert "Contas fechadas: 1 · R$ 44,00" in respostas[0]  # com os 10% de serviço
    assert "1 caixa(s) aberto(s)" in respostas[1]
    assert "estoque em dia" in respostas[2]
    assert "/vendas" in respostas[3]
    # A mesma mensagem não é respondida duas vezes.
    assert await responder_telegram({}) == 0


async def test_chat_nao_autorizado_so_recebe_o_id(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _ = await _ligado(db, client)
    r = await client.post(
        "/api/admin/telegram/simular", json={"chat_id": 999, "texto": "/vendas"}, headers=h
    )
    assert "não está autorizado" in r.json()["resposta"] and "999" in r.json()["resposta"]
    assert "R$" not in r.json()["resposta"]
    r = await client.post(
        "/api/admin/telegram/simular", json={"chat_id": 999, "texto": "/id"}, headers=h
    )
    assert r.json()["resposta"] == "O número deste chat é 999."
    r = await client.post(
        "/api/admin/telegram/simular", json={"chat_id": DONO, "texto": "/vendas@meubot"}, headers=h
    )
    assert "vendas de hoje" in r.json()["resposta"]


async def test_aviso_diario_de_validade(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _ = await _ligado(db, client)
    r = await client.post(
        "/api/admin/estoque/insumos", json={"nome": "Creme de leite", "unidade": "un"}, headers=h
    )
    await client.post(
        f"/api/admin/estoque/insumos/{r.json()['id']}/movimentos",
        json={
            "tipo": "entrada",
            "quantidade": "6",
            "validade": (hoje_na_loja() + timedelta(days=1)).isoformat(),
            "lote": "A1",
        },
        headers=h,
    )
    loja = await db.get(Loja, loja.id)
    await db.refresh(loja)
    assert await telegram.avisar_validades(db, loja) == 1
    assert await telegram.avisar_validades(db, loja) == 0  # uma vez por dia
    texto = (await fake_respostas(loja.id))[-1]["texto"]
    assert "Creme de leite (lote A1): 6 un, vence em 1 dia(s)" in texto


async def test_config_api_exige_token_e_guarda_cifrado(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, *_ = await cenario(db, client)
    r = await client.put("/api/admin/telegram", json={"provedor": "api"}, headers=h)
    assert r.json()["erro"] == "config_incompleta"
    r = await client.put(
        "/api/admin/telegram", json={"provedor": "api", "token": "123:abc"}, headers=h
    )
    assert r.json()["token_definido"] is True
    loja = await db.get(Loja, loja.id)
    await db.refresh(loja)
    assert "123:abc" not in json.dumps(loja.config)


async def test_contrato_http_do_telegram() -> None:
    chamadas: list[tuple[str, dict]] = []

    def responder(req: httpx.Request) -> httpx.Response:
        corpo = json.loads(req.content or b"{}")
        chamadas.append((req.url.path, corpo))
        if req.url.path.endswith("/getUpdates"):
            return httpx.Response(200, json={"ok": True, "result": [{"update_id": 7}]})
        if req.url.path.endswith("/getMe"):
            return httpx.Response(200, json={"ok": True, "result": {"username": "lojabot"}})
        return httpx.Response(200, json={"ok": True, "result": {}})

    api = TelegramApi("123:abc", transport=httpx.MockTransport(responder))
    assert await api.atualizacoes(5) == [{"update_id": 7}]
    await api.enviar(42, "oi")
    assert await api.quem_sou() == "lojabot"
    assert chamadas[0] == (
        "/bot123:abc/getUpdates",
        {"timeout": 0, "allowed_updates": ["message"], "offset": 5},
    )
    assert chamadas[1] == ("/bot123:abc/sendMessage", {"chat_id": 42, "text": "oi"})

    recusa = TelegramApi(
        "123:abc", transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"ok": False}))
    )
    try:
        await recusa.quem_sou()
        raise AssertionError("devia falhar")
    except telegram.ErroTelegram as e:
        assert "recusou" in str(e)
