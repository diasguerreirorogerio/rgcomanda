"""Rotas públicas (sem login).

Nesta fase: cardápio por slug da loja. Na Fase 4 entram as rotas por
`qr_token` (mesa/balcão), que reaproveitam o mesmo serviço de cardápio.
"""

import hashlib
import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.erros import ErroApi
from app.models import Loja
from app.services.cardapio import aplicar_horario, obter_estrutura
from app.tenancy import ativar_loja

router = APIRouter(prefix="/publico", tags=["público"])


def resposta_com_etag(request: Request, corpo: dict) -> Response:
    """JSON com ETag: o navegador revalida e recebe 304 se nada mudou."""
    dados = json.dumps(corpo, ensure_ascii=False, separators=(",", ":")).encode()
    etag = f'W/"{hashlib.sha256(dados).hexdigest()[:32]}"'
    cabecalhos = {"ETag": etag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=cabecalhos)
    return Response(dados, media_type="application/json", headers=cabecalhos)


@router.get("/lojas/{slug}/cardapio")
async def cardapio_da_loja(
    slug: str, request: Request, db: AsyncSession = Depends(get_db)
) -> Response:
    loja = await db.scalar(select(Loja).where(Loja.slug == slug.lower(), Loja.ativo.is_(True)))
    if loja is None:
        raise ErroApi("loja_nao_encontrada", "Loja não encontrada.", 404)
    await ativar_loja(db, loja.id)
    estrutura = await obter_estrutura(db, loja)
    return resposta_com_etag(request, aplicar_horario(estrutura, datetime.now(UTC)))
