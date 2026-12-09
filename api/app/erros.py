"""Formato padrão de erro da API: {"erro", "mensagem", "detalhes"}."""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger(__name__)


class ErroApi(Exception):
    """Erro de negócio com código estável, mensagem legível e detalhes opcionais."""

    def __init__(
        self,
        codigo: str,
        mensagem: str,
        status: int = 400,
        detalhes: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(mensagem)
        self.codigo = codigo
        self.mensagem = mensagem
        self.status = status
        self.detalhes = detalhes or {}


def corpo_erro(codigo: str, mensagem: str, detalhes: dict[str, Any] | None = None) -> dict:
    return {"erro": codigo, "mensagem": mensagem, "detalhes": detalhes or {}}


_CODIGOS_HTTP = {
    400: "requisicao_invalida",
    401: "nao_autenticado",
    403: "proibido",
    404: "nao_encontrado",
    405: "metodo_nao_permitido",
    409: "conflito",
    429: "muitas_requisicoes",
}


def registrar_handlers(app: FastAPI) -> None:
    @app.exception_handler(ErroApi)
    async def _erro_api(_: Request, exc: ErroApi) -> JSONResponse:
        return JSONResponse(corpo_erro(exc.codigo, exc.mensagem, exc.detalhes), exc.status)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        codigo = _CODIGOS_HTTP.get(exc.status_code, "erro_http")
        mensagem = exc.detail if isinstance(exc.detail, str) else "Erro na requisição."
        return JSONResponse(corpo_erro(codigo, mensagem), exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validacao(_: Request, exc: RequestValidationError) -> JSONResponse:
        campos = [
            {"campo": ".".join(str(p) for p in e["loc"]), "mensagem": e["msg"]}
            for e in exc.errors()
        ]
        return JSONResponse(
            corpo_erro("validacao", "Dados inválidos na requisição.", {"campos": campos}), 422
        )

    @app.exception_handler(Exception)
    async def _inesperado(_: Request, exc: Exception) -> JSONResponse:
        log.exception("erro_inesperado")
        return JSONResponse(
            corpo_erro("erro_interno", "Ocorreu um erro inesperado. Tente novamente."), 500
        )
