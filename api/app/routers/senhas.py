"""Painel de senhas (TV): rota pública lida pelo link secreto da loja."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.erros import ErroApi
from app.models import Loja
from app.ratelimit import limitar
from app.services import senhas
from app.tenancy import ativar_loja

router = APIRouter(prefix="/publico/senhas", tags=["público"])


@router.get("/{token}")
async def painel(
    token: str, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    if len(token) > 64:
        raise ErroApi("nao_encontrado", "Painel não encontrado.", 404)
    ip = request.client.host if request.client else "?"
    await limitar(f"senhas:ip:{ip}", 120)
    loja = await db.scalar(select(Loja).where(Loja.config["senhas"]["token"].astext == token))
    if loja is None or not loja.ativo or not senhas.config_senhas(loja)["ativo"]:
        raise ErroApi("nao_encontrado", "Painel não encontrado ou desligado.", 404)
    await ativar_loja(db, loja.id)
    return await senhas.painel(db, loja)
