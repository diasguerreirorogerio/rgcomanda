"""Adaptadores de envio pelo WhatsApp.

- `fake`: não envia nada; guarda a mensagem no Redis (para testes e para a
  loja ver o texto antes de ligar o envio real).
- `evolution`: Evolution API (servidor próprio com o WhatsApp da loja
  conectado por QR Code). Usa o formato da versão 2:
  `POST {url}/message/sendText/{instancia}` com `{"number", "text"}` e o
  header `apikey`. Outro provedor (Z-API, API oficial da Meta) entra
  como mais uma classe aqui.
"""

import json
from typing import Any, Protocol

import httpx

from app.redis import get_redis


class ErroEnvio(Exception):
    pass


class EnviadorWhatsapp(Protocol):
    nome: str

    async def enviar(self, numero: str, texto: str) -> None: ...


class FakeWhatsapp:
    nome = "fake"

    def __init__(self, loja_id: str) -> None:
        self.loja_id = loja_id

    async def enviar(self, numero: str, texto: str) -> None:
        chave = f"rgcomanda:fakewhatsapp:{self.loja_id}"
        await get_redis().lpush(chave, json.dumps({"numero": numero, "texto": texto}))
        await get_redis().ltrim(chave, 0, 49)
        await get_redis().expire(chave, 7 * 86400)


async def enviadas_fake(loja_id: Any) -> list[dict[str, str]]:
    itens = await get_redis().lrange(f"rgcomanda:fakewhatsapp:{loja_id}", 0, -1)
    return [json.loads(i) for i in itens]


class EvolutionWhatsapp:
    nome = "evolution"

    def __init__(
        self,
        url: str,
        instancia: str,
        apikey: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not url or not instancia or not apikey:
            raise ErroEnvio("Configure o endereço, a instância e a chave da Evolution API.")
        self.url = url.rstrip("/")
        self.instancia = instancia
        self.apikey = apikey
        self.transport = transport

    async def enviar(self, numero: str, texto: str) -> None:
        try:
            async with httpx.AsyncClient(
                base_url=self.url, timeout=20, transport=self.transport
            ) as cli:
                r = await cli.post(
                    f"/message/sendText/{self.instancia}",
                    json={"number": numero, "text": texto},
                    headers={"apikey": self.apikey},
                )
        except httpx.HTTPError as e:
            raise ErroEnvio(f"WhatsApp fora do ar: {e.__class__.__name__}") from e
        if r.status_code >= 400:
            raise ErroEnvio(f"O WhatsApp recusou a mensagem ({r.status_code}).")
