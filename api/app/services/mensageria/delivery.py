"""Adaptadores dos apps de delivery Rappi, 99Food e aiqfome.

Cada app tem dois modos:
- `fake`: um app de mentira guardado no Redis (o admin simula um pedido e ele
  chega pelo mesmo caminho de um pedido real).
- `api`: a API de parceiros do app, com polling de pedidos novos, como o iFood.

ATENÇÃO: os contratos da API de cada app abaixo são SUPOSTOS a partir da
documentação pública de parceiros e NÃO foram testados com uma conta real.
Antes de ligar o modo `api` numa loja, confira com a documentação e as
credenciais de parceiro de cada app (caminhos, autenticação e campos):

Rappi (Partners API v2, por país):
    POST {base}/restaurants/auth/v1/token/login/integrations
         {"client_id", "client_secret", "audience", "grant_type": "client_credentials"}
    GET  {base}/restaurants-integrations-public-api/api/v2/orders?storeId=...
    PUT  {base}/restaurants-integrations-public-api/api/v2/orders/{id}/take/{min}
    POST {base}/restaurants-integrations-public-api/api/v2/orders/{id}/ready-for-pickup

99Food (Open API de restaurantes):
    POST {base}/v1/auth/token        {"app_id", "app_secret", "grant_type"}
    GET  {base}/v1/orders?shop_id=...&status=new
    POST {base}/v1/orders/{id}/confirm | ready

aiqfome (API v2 da plataforma):
    POST {base}/oauth/token          (client_credentials)
    GET  {base}/api/v2/orders?store_id=...&status=new
    POST {base}/api/v2/orders/{id}/accept | ready
"""

import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.redis import get_redis


class ErroDelivery(Exception):
    pass


class AdaptadorDelivery(Protocol):
    app: str
    nome: str

    async def pedidos_novos(self) -> list[dict[str, Any]]: ...

    async def acao(self, externo_id: str, acao: str) -> None: ...


# --- Fake -----------------------------------------------------------------------------


def _chave(app: str, loja_id: Any, parte: str) -> str:
    return f"rgcomanda:fakedelivery:{app}:{loja_id}:{parte}"


class FakeDelivery:
    nome = "fake"

    def __init__(self, app: str, loja_id: Any) -> None:
        self.app = app
        self.loja_id = loja_id

    async def pedidos_novos(self) -> list[dict[str, Any]]:
        r = get_redis()
        k = _chave(self.app, self.loja_id, "novos")
        itens = await r.lrange(k, 0, -1)
        if itens:
            await r.delete(k)
        return [json.loads(i) for i in itens]

    async def acao(self, externo_id: str, acao: str) -> None:
        r = get_redis()
        k = _chave(self.app, self.loja_id, "acoes")
        await r.rpush(k, json.dumps({"pedido": externo_id, "acao": acao}))
        await r.expire(k, 7 * 86400)


async def fake_novo_pedido(app: str, loja_id: Any, pedido: dict[str, Any]) -> str:
    r = get_redis()
    pedido.setdefault("id", str(uuid.uuid4()))
    k = _chave(app, loja_id, "novos")
    await r.rpush(k, json.dumps(pedido))
    await r.expire(k, 7 * 86400)
    return str(pedido["id"])


async def fake_acoes(app: str, loja_id: Any) -> list[dict[str, str]]:
    itens = await get_redis().lrange(_chave(app, loja_id, "acoes"), 0, -1)
    return [json.loads(i) for i in itens]


# --- APIs reais (contratos supostos: ver o topo do arquivo) ------------------------------


@dataclass(frozen=True)
class Contrato:
    base_url: str
    token: str  # caminho do token
    corpo_token: Any  # (client_id, client_secret, loja_externa) -> dict
    form: bool  # token por formulário (True) ou JSON
    lista: str  # caminho da lista de pedidos novos (com {loja})
    chave_lista: str | None  # onde vem a lista na resposta (None: a resposta é a lista)
    acoes: dict[str, tuple[str, str]]  # acao -> (método, caminho com {id})


CONTRATOS: dict[str, Contrato] = {
    "rappi": Contrato(
        base_url="https://services.rappi.com.br",
        token="/restaurants/auth/v1/token/login/integrations",
        corpo_token=lambda cid, seg, _: {
            "client_id": cid,
            "client_secret": seg,
            "audience": "https://int-public-api-v2/api",
            "grant_type": "client_credentials",
        },
        form=False,
        lista="/restaurants-integrations-public-api/api/v2/orders?storeId={loja}",
        chave_lista=None,
        acoes={
            "confirmar": ("PUT", "/restaurants-integrations-public-api/api/v2/orders/{id}/take/20"),
            "pronto": (
                "POST",
                "/restaurants-integrations-public-api/api/v2/orders/{id}/ready-for-pickup",
            ),
        },
    ),
    "99food": Contrato(
        base_url="https://openapi.99food.com.br",
        token="/v1/auth/token",
        corpo_token=lambda cid, seg, _: {
            "app_id": cid,
            "app_secret": seg,
            "grant_type": "client_credentials",
        },
        form=False,
        lista="/v1/orders?shop_id={loja}&status=new",
        chave_lista="data",
        acoes={
            "confirmar": ("POST", "/v1/orders/{id}/confirm"),
            "pronto": ("POST", "/v1/orders/{id}/ready"),
        },
    ),
    "aiqfome": Contrato(
        base_url="https://plataforma.aiqfome.com",
        token="/oauth/token",
        corpo_token=lambda cid, seg, _: {
            "client_id": cid,
            "client_secret": seg,
            "grant_type": "client_credentials",
        },
        form=True,
        lista="/api/v2/orders?store_id={loja}&status=new",
        chave_lista="data",
        acoes={
            "confirmar": ("POST", "/api/v2/orders/{id}/accept"),
            "pronto": ("POST", "/api/v2/orders/{id}/ready"),
        },
    ),
}

_tokens: dict[str, tuple[str, float]] = {}


class ApiDelivery:
    nome = "api"

    def __init__(
        self,
        app: str,
        loja_externa: str,
        client_id: str,
        client_secret: str,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if app not in CONTRATOS:
            raise ErroDelivery("App de delivery desconhecido.")
        if not loja_externa or not client_id or not client_secret:
            raise ErroDelivery("Configure o código da loja no app e as credenciais de parceiro.")
        self.app = app
        self.contrato = CONTRATOS[app]
        self.loja_externa = loja_externa
        self.client_id = client_id
        self.client_secret = client_secret
        self.base_url = (base_url or self.contrato.base_url).rstrip("/")
        self.transport = transport

    def _cliente(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=15, transport=self.transport)

    async def _token(self, cli: httpx.AsyncClient) -> str:
        chave = f"{self.app}:{self.client_id}"
        guardado = _tokens.get(chave)
        if guardado and guardado[1] > time.monotonic() + 60:
            return guardado[0]
        corpo = self.contrato.corpo_token(self.client_id, self.client_secret, self.loja_externa)
        try:
            if self.contrato.form:
                r = await cli.post(self.contrato.token, data=corpo)
            else:
                r = await cli.post(self.contrato.token, json=corpo)
        except httpx.HTTPError as exc:
            raise ErroDelivery(f"Sem conexão com o app: {exc.__class__.__name__}.") from exc
        if r.status_code != 200:
            raise ErroDelivery(f"O app recusou as credenciais (HTTP {r.status_code}).")
        dados = r.json()
        token = dados.get("access_token") or dados.get("accessToken") or dados.get("token")
        if not token:
            raise ErroDelivery("O app não devolveu o token de acesso.")
        expira = int(dados.get("expires_in") or dados.get("expiresIn") or 3600)
        _tokens[chave] = (token, time.monotonic() + expira)
        return token

    async def _chamar(self, metodo: str, caminho: str, **kw: Any) -> httpx.Response:
        async with self._cliente() as cli:
            token = await self._token(cli)
            try:
                r = await cli.request(
                    metodo, caminho, headers={"Authorization": f"Bearer {token}"}, **kw
                )
            except httpx.HTTPError as exc:
                raise ErroDelivery(f"Sem conexão com o app: {exc.__class__.__name__}.") from exc
        if r.status_code == 401:
            _tokens.pop(f"{self.app}:{self.client_id}", None)
        if r.status_code >= 400:
            raise ErroDelivery(f"O app respondeu HTTP {r.status_code}.")
        return r

    async def pedidos_novos(self) -> list[dict[str, Any]]:
        r = await self._chamar("GET", self.contrato.lista.format(loja=self.loja_externa))
        if r.status_code == 204 or not r.content:
            return []
        corpo = r.json()
        if self.contrato.chave_lista:
            corpo = (corpo or {}).get(self.contrato.chave_lista) or []
        return list(corpo or [])

    async def acao(self, externo_id: str, acao: str) -> None:
        metodo, caminho = self.contrato.acoes[acao]
        await self._chamar(metodo, caminho.format(id=externo_id))
