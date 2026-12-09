"""Logs estruturados em JSON.

Campos de contexto (`loja_id`, `sessao_id`, `pedido_id`) são propagados via
`contextvars` e incluídos automaticamente em cada linha de log.
"""

import logging
import sys
from contextvars import ContextVar

from pythonjsonlogger.json import JsonFormatter

loja_id_ctx: ContextVar[str | None] = ContextVar("loja_id", default=None)
sessao_id_ctx: ContextVar[str | None] = ContextVar("sessao_id", default=None)
pedido_id_ctx: ContextVar[str | None] = ContextVar("pedido_id", default=None)


class _ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        for nome, var in (
            ("loja_id", loja_id_ctx),
            ("sessao_id", sessao_id_ctx),
            ("pedido_id", pedido_id_ctx),
        ):
            valor = var.get()
            if valor is not None and not hasattr(record, nome):
                setattr(record, nome, valor)
        return True


def configurar_logs(nivel: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        JsonFormatter(
            "%(asctime)s %(levelname)s %(name)s %(message)s",
            rename_fields={"asctime": "ts", "levelname": "nivel", "name": "logger"},
        )
    )
    handler.addFilter(_ContextFilter())
    raiz = logging.getLogger()
    raiz.handlers[:] = [handler]
    raiz.setLevel(nivel)
