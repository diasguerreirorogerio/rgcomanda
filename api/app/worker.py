"""Worker ARQ: jobs em segundo plano.

- `expirar_sessoes`: a cada 10 min, regra 6.1 (sessões paradas) e LGPD.
- A conciliação Pix (a cada 2 min) entra na Fase 8.
"""

import logging
from datetime import UTC, datetime
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.logs import configurar_logs
from app.models import Loja
from app.services.sessao import expirar_sessoes_inativas

log = logging.getLogger("app.worker")


async def ping(ctx: dict[str, Any]) -> str:
    """Job trivial usado para verificar que o worker está processando."""
    return "pong"


async def heartbeat(ctx: dict[str, Any]) -> None:
    await ctx["redis"].set("rgcomanda:worker:heartbeat", "1", ex=180)
    log.info("worker_heartbeat")


async def expirar_sessoes(ctx: dict[str, Any]) -> dict[str, int]:
    """Percorre as lojas ativas, uma transação por loja."""
    totais = {"canceladas": 0, "sinalizadas": 0, "nomes_apagados": 0}
    async with SessionLocal() as db:
        lojas = list(await db.scalars(select(Loja).where(Loja.ativo.is_(True))))
        await db.commit()
        for loja in lojas:
            try:
                r = await expirar_sessoes_inativas(db, loja, datetime.now(UTC))
                await db.commit()
            except Exception:
                await db.rollback()
                log.exception("expirar_sessoes_falhou", extra={"loja_id": str(loja.id)})
                continue
            for k, v in r.items():
                totais[k] += v
    if any(totais.values()):
        log.info("sessoes_expiradas", extra=totais)
    return totais


async def startup(ctx: dict[str, Any]) -> None:
    configurar_logs(get_settings().log_level)
    log.info("worker_iniciado")


class WorkerSettings:
    functions = [ping, expirar_sessoes]
    cron_jobs = [
        cron(heartbeat, second=0),
        cron(expirar_sessoes, minute=set(range(0, 60, 10)), second=30),
    ]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
