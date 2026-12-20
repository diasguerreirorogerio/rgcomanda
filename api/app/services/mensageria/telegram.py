"""Adaptadores do bot do Telegram (Bot API).

- `fake`: um Telegram de mentira guardado no Redis. O teste (ou o admin, no
  modo de teste) põe uma mensagem na fila e lê as respostas do bot.
- `api`: a Bot API oficial (`https://api.telegram.org/bot<token>/<método>`):
  `getUpdates` (long polling curto, sem webhook: funciona atrás de qualquer
  rede), `sendMessage` e `getMe`.
"""

import json
from typing import Any, Protocol

import httpx

from app.redis import get_redis

BASE_URL = "https://api.telegram.org"


class ErroTelegram(Exception):
    pass


class BotTelegram(Protocol):
    nome: str

    async def atualizacoes(self, offset: int | None) -> list[dict[str, Any]]: ...

    async def enviar(self, chat_id: int, texto: str) -> None: ...

    async def quem_sou(self) -> str: ...


# --- Fake -----------------------------------------------------------------------------


def _chave(loja_id: Any, parte: str) -> str:
    return f"rgcomanda:faketelegram:{loja_id}:{parte}"


class FakeTelegram:
    nome = "fake"

    def __init__(self, loja_id: Any) -> None:
        self.loja_id = loja_id

    async def atualizacoes(self, offset: int | None) -> list[dict[str, Any]]:
        itens = [json.loads(i) for i in await get_redis().lrange(_chave(self.loja_id, "in"), 0, -1)]
        return [u for u in itens if offset is None or u["update_id"] >= offset]

    async def enviar(self, chat_id: int, texto: str) -> None:
        r = get_redis()
        await r.rpush(_chave(self.loja_id, "out"), json.dumps({"chat_id": chat_id, "texto": texto}))
        await r.expire(_chave(self.loja_id, "out"), 7 * 86400)

    async def quem_sou(self) -> str:
        return "bot_de_teste"


async def fake_mensagem(loja_id: Any, chat_id: int, texto: str) -> int:
    """Põe uma mensagem recebida no Telegram de mentira."""
    r = get_redis()
    update_id = int(await r.incr(_chave(loja_id, "seq")))
    msg = {
        "update_id": update_id,
        "message": {"chat": {"id": chat_id, "type": "private"}, "text": texto},
    }
    await r.rpush(_chave(loja_id, "in"), json.dumps(msg))
    await r.expire(_chave(loja_id, "in"), 7 * 86400)
    return update_id


async def fake_respostas(loja_id: Any) -> list[dict[str, Any]]:
    return [json.loads(i) for i in await get_redis().lrange(_chave(loja_id, "out"), 0, -1)]


# --- API real -------------------------------------------------------------------------


class TelegramApi:
    nome = "api"

    def __init__(
        self,
        token: str,
        base_url: str = BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not token or ":" not in token:
            raise ErroTelegram("Informe o token do bot (o BotFather mostra ao criar o bot).")
        self.token = token
        self.base_url = base_url.rstrip("/")
        self.transport = transport

    async def _chamar(self, metodo: str, dados: dict[str, Any]) -> Any:
        try:
            async with httpx.AsyncClient(timeout=15, transport=self.transport) as cli:
                r = await cli.post(f"{self.base_url}/bot{self.token}/{metodo}", json=dados)
        except httpx.HTTPError as exc:
            raise ErroTelegram(f"Sem conexão com o Telegram: {exc.__class__.__name__}.") from exc
        try:
            corpo = r.json()
        except ValueError:
            corpo = {}
        if r.status_code == 401:
            raise ErroTelegram("O Telegram recusou o token do bot.")
        if r.status_code >= 400 or not corpo.get("ok"):
            raise ErroTelegram(
                f"O Telegram respondeu HTTP {r.status_code}: {corpo.get('description', '')}"[:200]
            )
        return corpo.get("result")

    async def atualizacoes(self, offset: int | None) -> list[dict[str, Any]]:
        dados: dict[str, Any] = {"timeout": 0, "allowed_updates": ["message"]}
        if offset is not None:
            dados["offset"] = offset
        return list(await self._chamar("getUpdates", dados) or [])

    async def enviar(self, chat_id: int, texto: str) -> None:
        await self._chamar("sendMessage", {"chat_id": chat_id, "text": texto[:4000]})

    async def quem_sou(self) -> str:
        eu = await self._chamar("getMe", {})
        return str((eu or {}).get("username") or "")
