"""Adaptadores da API de pedidos do iFood (Merchant API).

- `fake`: um iFood de mentira guardado no Redis. O admin "simula" um pedido
  e ele chega pelo mesmo caminho de um pedido real (evento, detalhes, ack).
- `api`: a Merchant API do iFood. Contrato assumido (versão 1.0 dos
  endpoints de pedido, conferir com a documentação do iFood antes de ligar):
    POST /authentication/v1.0/oauth/token   (client_credentials, form)
    GET  /order/v1.0/events:polling         (header x-polling-merchants)
    POST /order/v1.0/events/acknowledgment  ([{"id": ...}])
    GET  /order/v1.0/orders/{id}
    POST /order/v1.0/orders/{id}/confirm | readyToPickup | dispatch
"""

import json
import time
import uuid
from typing import Any, Protocol

import httpx

from app.redis import get_redis

BASE_URL = "https://merchant-api.ifood.com.br"
ACOES = {"confirmar": "confirm", "pronto": "readyToPickup", "despachar": "dispatch"}


class ErroIfood(Exception):
    pass


class AdaptadorIfood(Protocol):
    nome: str

    async def eventos(self) -> list[dict[str, Any]]: ...

    async def confirmar_recebimento(self, ids: list[str]) -> None: ...

    async def pedido(self, order_id: str) -> dict[str, Any]: ...

    async def acao(self, order_id: str, acao: str) -> None: ...


# --- Fake -----------------------------------------------------------------------------


def _chave(loja_id: Any, parte: str) -> str:
    return f"rgcomanda:fakeifood:{loja_id}:{parte}"


class FakeIfood:
    nome = "fake"

    def __init__(self, loja_id: Any) -> None:
        self.loja_id = loja_id

    async def eventos(self) -> list[dict[str, Any]]:
        itens = await get_redis().lrange(_chave(self.loja_id, "eventos"), 0, -1)
        return [json.loads(i) for i in itens]

    async def confirmar_recebimento(self, ids: list[str]) -> None:
        r = get_redis()
        for bruto in await r.lrange(_chave(self.loja_id, "eventos"), 0, -1):
            if json.loads(bruto)["id"] in ids:
                await r.lrem(_chave(self.loja_id, "eventos"), 1, bruto)

    async def pedido(self, order_id: str) -> dict[str, Any]:
        bruto = await get_redis().hget(_chave(self.loja_id, "pedidos"), order_id)
        if bruto is None:
            raise ErroIfood("Pedido não encontrado no iFood.")
        return json.loads(bruto)

    async def acao(self, order_id: str, acao: str) -> None:
        r = get_redis()
        await r.rpush(_chave(self.loja_id, "acoes"), json.dumps({"pedido": order_id, "acao": acao}))
        await r.expire(_chave(self.loja_id, "acoes"), 7 * 86400)


async def fake_novo_pedido(loja_id: Any, pedido: dict[str, Any]) -> str:
    """Coloca um pedido no iFood de mentira (evento PLACED)."""
    r = get_redis()
    order_id = pedido.setdefault("id", str(uuid.uuid4()))
    await r.hset(_chave(loja_id, "pedidos"), order_id, json.dumps(pedido))
    await r.expire(_chave(loja_id, "pedidos"), 7 * 86400)
    await fake_evento(loja_id, order_id, "PLC")
    return order_id


async def fake_evento(loja_id: Any, order_id: str, codigo: str) -> None:
    r = get_redis()
    evento = {"id": str(uuid.uuid4()), "code": codigo, "orderId": order_id}
    await r.rpush(_chave(loja_id, "eventos"), json.dumps(evento))
    await r.expire(_chave(loja_id, "eventos"), 7 * 86400)


async def fake_acoes(loja_id: Any) -> list[dict[str, str]]:
    return [json.loads(i) for i in await get_redis().lrange(_chave(loja_id, "acoes"), 0, -1)]


# --- API real -------------------------------------------------------------------------

_tokens: dict[str, tuple[str, float]] = {}


class IfoodApi:
    nome = "api"

    def __init__(
        self,
        merchant_id: str,
        client_id: str,
        client_secret: str,
        base_url: str = BASE_URL,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not merchant_id or not client_id or not client_secret:
            raise ErroIfood("Configure o código da loja no iFood e as credenciais do aplicativo.")
        self.merchant_id = merchant_id
        self.client_id = client_id
        self.client_secret = client_secret
        self.base_url = base_url.rstrip("/")
        self.transport = transport

    def _cliente(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=15, transport=self.transport)

    async def _token(self, cli: httpx.AsyncClient) -> str:
        guardado = _tokens.get(self.client_id)
        if guardado and guardado[1] > time.monotonic() + 60:
            return guardado[0]
        r = await cli.post(
            "/authentication/v1.0/oauth/token",
            data={
                "grantType": "client_credentials",
                "clientId": self.client_id,
                "clientSecret": self.client_secret,
            },
        )
        if r.status_code != 200:
            raise ErroIfood(f"iFood recusou as credenciais (HTTP {r.status_code}).")
        corpo = r.json()
        token = corpo.get("accessToken") or corpo.get("access_token")
        if not token:
            raise ErroIfood("iFood não devolveu o token de acesso.")
        expira = int(corpo.get("expiresIn") or corpo.get("expires_in") or 3600)
        _tokens[self.client_id] = (token, time.monotonic() + expira)
        return token

    async def _chamar(self, metodo: str, caminho: str, **kw: Any) -> httpx.Response:
        async with self._cliente() as cli:
            token = await self._token(cli)
            headers = {"Authorization": f"Bearer {token}", **kw.pop("headers", {})}
            try:
                r = await cli.request(metodo, caminho, headers=headers, **kw)
            except httpx.HTTPError as exc:
                raise ErroIfood(f"Sem conexão com o iFood: {exc.__class__.__name__}.") from exc
        if r.status_code == 401:
            _tokens.pop(self.client_id, None)
        if r.status_code >= 400:
            raise ErroIfood(f"iFood respondeu HTTP {r.status_code}.")
        return r

    async def eventos(self) -> list[dict[str, Any]]:
        r = await self._chamar(
            "GET",
            "/order/v1.0/events:polling",
            headers={"x-polling-merchants": self.merchant_id},
        )
        if r.status_code == 204 or not r.content:
            return []
        return list(r.json())

    async def confirmar_recebimento(self, ids: list[str]) -> None:
        if ids:
            await self._chamar(
                "POST", "/order/v1.0/events/acknowledgment", json=[{"id": i} for i in ids]
            )

    async def pedido(self, order_id: str) -> dict[str, Any]:
        return (await self._chamar("GET", f"/order/v1.0/orders/{order_id}")).json()

    async def acao(self, order_id: str, acao: str) -> None:
        await self._chamar("POST", f"/order/v1.0/orders/{order_id}/{ACOES[acao]}")
