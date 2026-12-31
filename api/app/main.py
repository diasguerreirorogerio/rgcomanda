"""Ponto de entrada da API do RG Comanda."""

import mimetypes
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import Settings, get_settings
from app.db import engine
from app.erros import registrar_handlers
from app.logs import configurar_logs
from app.redis import close_redis
from app.routers import (
    admin,
    admin_cardapio,
    admin_config,
    admin_estoque,
    admin_fidelidade,
    admin_fiscal,
    admin_idiomas,
    admin_integracoes,
    admin_pontos,
    admin_relatorios,
    admin_vendas,
    assinatura,
    atendente,
    auth,
    cadastro,
    caixa,
    compras,
    entregas,
    equipe,
    fiado,
    fila_espera,
    gestao,
    health,
    impressao,
    operacao,
    painel,
    plataforma,
    producao,
    publico,
    rastreio,
    rede,
    reservas,
    senhas,
    tef,
    tempo_real,
    vales,
    webhooks,
)
from app.seguranca import SegurancaMiddleware
from app.services.armazenamento import URL_BASE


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
    app.add_middleware(
        SegurancaMiddleware,
        limite_por_min=s.rate_limit_ip_min,
        hsts=s.app_env == "prod",
    )
    registrar_handlers(app)
    for r in (
        health.router,
        auth.router,
        admin.router,
        operacao.router_admin,
        admin_cardapio.router,
        admin_pontos.router,
        admin_estoque.router,
        admin_fidelidade.router,
        senhas.router,
        # Antes de `publico.router`, que tem a rota curinga /publico/{qr_token}.
        fila_espera.router_publico,
        vales.router_publico,
        rastreio.router,
        publico.router,
        painel.router,
        operacao.router_equipe,
        atendente.router,
        caixa.router,
        admin_config.router,
        admin_relatorios.router,
        plataforma.router,
        assinatura.router_loja,
        assinatura.router_plataforma,
        cadastro.router,
        webhooks.router,
        tempo_real.router,
        impressao.router_admin,
        impressao.router_agente,
        impressao.router_painel,
        admin_fiscal.router,
        tef.router_caixa,
        tef.router_agente,
        admin_integracoes.router,
        admin_vendas.router,
        rede.router_admin,
        rede.router_plataforma,
        reservas.router_publico,
        reservas.router_equipe,
        reservas.router_admin,
        entregas.router_admin,
        entregas.router_caixa,
        admin_idiomas.router,
        compras.router,
        fila_espera.router_equipe,
        fila_espera.router_admin,
        producao.router_agente,
        producao.router_equipe,
        vales.router_caixa,
        vales.router_admin,
        fiado.router_caixa,
        fiado.router_admin,
        gestao.router,
        equipe.router_ponto,
        equipe.router_rodizio,
    ):
        app.include_router(r, prefix="/api")
    _montar_arquivos(app, s)
    return app


def _montar_arquivos(app: FastAPI, s: Settings) -> None:
    """Serve os uploads do armazenamento local em /api/arquivos."""
    if s.storage_backend != "local":
        return
    # Imagens slim nem sempre têm /etc/mime.types com WebP.
    mimetypes.add_type("image/webp", ".webp")
    pasta = Path(s.storage_path)
    pasta.mkdir(parents=True, exist_ok=True)
    app.mount(URL_BASE, StaticFiles(directory=pasta), name="arquivos")


app = create_app()
