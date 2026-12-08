"""Ponto de entrada da API do RG Comanda."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import engine
from app.erros import registrar_handlers
from app.logs import configurar_logs
from app.redis import close_redis
from app.routers import admin, auth, health


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await close_redis()
    await engine.dispose()


def create_app() -> FastAPI:
    s = get_settings()
    configurar_logs(s.log_level)

    app = FastAPI(
        title=f"{s.product_name} API",
        description=f"API do {s.rodape}.",
        version="0.1.0",
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    registrar_handlers(app)
    for r in (health.router, auth.router, admin.router):
        app.include_router(r, prefix="/api")
    return app


app = create_app()
