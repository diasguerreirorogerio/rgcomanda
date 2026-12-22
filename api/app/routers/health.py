"""Healthcheck: verifica banco e Redis e informa a versão (commit) no ar."""

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.redis import get_redis

router = APIRouter(tags=["infra"])
log = logging.getLogger(__name__)


@router.get("/health")
async def health(db: AsyncSession = Depends(get_db)) -> JSONResponse:
    checks: dict[str, str] = {}
    try:
        await db.execute(text("SELECT 1"))
        checks["banco"] = "ok"
    except Exception:  # noqa: BLE001
        log.exception("health_banco_falhou")
        checks["banco"] = "falha"
    try:
        await get_redis().ping()
        checks["redis"] = "ok"
    except Exception:  # noqa: BLE001
        log.exception("health_redis_falhou")
        checks["redis"] = "falha"

    ok = all(v == "ok" for v in checks.values())
    s = get_settings()
    return JSONResponse(
        {
            "status": "ok" if ok else "degradado",
            "produto": s.product_name,
            "versao": s.app_versao,
            "checks": checks,
        },
        status_code=200 if ok else 503,
    )
