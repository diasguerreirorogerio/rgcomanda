"""Worker ARQ: jobs em segundo plano.

Fases seguintes registram aqui a conciliação Pix (a cada 2 min) e a
expiração de sessões inativas.
"""

import logging
from typing import Any

from arq import cron
from arq.connections import RedisSettings

from app.config import get_settings
from app.logs import configurar_logs

log = logging.getLogger("app.worker")


async def ping(ctx: dict[str, Any]) -> str:
    """Job trivial usado para verificar que o worker está processando."""
    return "pong"


async def heartbeat(ctx: dict[str, Any]) -> None:
    await ctx["redis"].set("rgcomanda:worker:heartbeat", "1", ex=180)
    log.info("worker_heartbeat")


async def startup(ctx: dict[str, Any]) -> None:
    configurar_logs(get_settings().log_level)
    log.info("worker_iniciado")


class WorkerSettings:
    functions = [ping]
    cron_jobs = [cron(heartbeat, second=0)]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
