"""Adaptador HTTP para a ApiNotas (emissão de NFC-e com ACBrLib).

O contrato da ApiNotas não estava documentado quando este adaptador foi
escrito, então ele assume um formato simples e deixa os caminhos
configuráveis (por loja, em `loja.config["fiscal"]`, ou pelas variáveis
APINOTAS_URL e APINOTAS_TOKEN):

- POST {url}{caminho_emitir}            corpo: os dados da nota (JSON)
- GET  {url}{caminho_consultar}         `{id}` é trocado pelo id da nota
- POST {url}{caminho_cancelar}          corpo: {"motivo": "..."}

Autenticação: `Authorization: Bearer {token}`.

Resposta esperada (campos lidos, os demais são guardados em `resposta`):
`id`, `status` (autorizada | rejeitada | processando | cancelada, ou o
código cStat da SEFAZ: 100 autorizada, 135 cancelada, 103/105 em
processamento), `numero`, `serie`, `chave`, `protocolo`, `danfe_url`
(ou `url_danfe`) e `motivo` (ou `mensagem`). Se o contrato real for outro,
só este arquivo muda.
"""

from typing import Any

import httpx

from app.services.fiscal.base import ErroFiscal, FiscalAdapter, ResultadoFiscal

CAMINHOS_PADRAO = {
    "caminho_emitir": "/nfce",
    "caminho_consultar": "/nfce/{id}",
    "caminho_cancelar": "/nfce/{id}/cancelar",
}

_CSTAT = {"100": "autorizada", "150": "autorizada", "135": "cancelada", "155": "cancelada"}
_PROCESSANDO = {"103", "105", "processando", "pendente", "em_processamento"}


def _status(bruto: dict[str, Any]) -> str:
    s = str(bruto.get("status") or bruto.get("cStat") or bruto.get("cstat") or "").lower()
    if s in ("autorizada", "autorizado", "rejeitada", "rejeitado", "cancelada", "cancelado"):
        return s[:-1] + "a"
    if s in _CSTAT:
        return _CSTAT[s]
    if s in _PROCESSANDO:
        return "processando"
    return "rejeitada"


def _int(v: Any) -> int | None:
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _resultado(bruto: dict[str, Any]) -> ResultadoFiscal:
    return ResultadoFiscal(
        status=_status(bruto),
        externo_id=str(bruto["id"]) if bruto.get("id") is not None else None,
        numero=_int(bruto.get("numero")),
        serie=_int(bruto.get("serie")),
        chave=(bruto.get("chave") or None),
        protocolo=(str(bruto["protocolo"]) if bruto.get("protocolo") else None),
        url_danfe=bruto.get("danfe_url") or bruto.get("url_danfe"),
        mensagem=(bruto.get("motivo") or bruto.get("mensagem") or bruto.get("xMotivo")),
        bruto=bruto,
    )


class ApiNotasFiscal(FiscalAdapter):
    nome = "apinotas"

    def __init__(
        self,
        url: str,
        token: str,
        caminhos: dict[str, str] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        if not url:
            raise ErroFiscal("Informe o endereço da ApiNotas.")
        self.url = url.rstrip("/")
        self.token = token
        self.caminhos = {**CAMINHOS_PADRAO, **{k: v for k, v in (caminhos or {}).items() if v}}
        self.transport = transport
        self.timeout = timeout

    async def _chamar(self, metodo: str, caminho: str, json: Any = None) -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            async with httpx.AsyncClient(
                base_url=self.url, timeout=self.timeout, transport=self.transport
            ) as cli:
                r = await cli.request(metodo, caminho, json=json, headers=headers)
        except httpx.HTTPError as e:
            raise ErroFiscal(f"ApiNotas fora do ar: {e.__class__.__name__}") from e
        if r.status_code >= 500 or r.status_code in (401, 403, 404, 408, 429):
            raise ErroFiscal(f"ApiNotas respondeu {r.status_code}.")
        try:
            corpo = r.json()
        except ValueError as e:
            raise ErroFiscal("ApiNotas respondeu algo que não é JSON.") from e
        if not isinstance(corpo, dict):
            raise ErroFiscal("Resposta inesperada da ApiNotas.")
        if r.status_code >= 400 and not (corpo.get("status") or corpo.get("cStat")):
            corpo.setdefault("status", "rejeitada")
        return corpo

    async def emitir(self, sessao_id: str, dados: dict[str, Any]) -> ResultadoFiscal:
        return _resultado(await self._chamar("POST", self.caminhos["caminho_emitir"], dados))

    async def consultar(self, externo_id: str) -> ResultadoFiscal:
        caminho = self.caminhos["caminho_consultar"].replace("{id}", externo_id)
        return _resultado(await self._chamar("GET", caminho))

    async def cancelar(self, externo_id: str, motivo: str) -> ResultadoFiscal:
        caminho = self.caminhos["caminho_cancelar"].replace("{id}", externo_id)
        return _resultado(await self._chamar("POST", caminho, {"motivo": motivo}))
