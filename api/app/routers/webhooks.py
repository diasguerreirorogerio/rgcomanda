"""Webhooks dos PSPs Pix e do cartão online.

A notificação só diz "olhe este txid": o pagamento é confirmado pela
consulta ao PSP (`pix.processar_txid`), nunca pelo conteúdo recebido.
Idempotente: repetir a notificação não muda nada.
"""

import logging
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.erros import ErroApi
from app.models import Loja
from app.services import assinatura, cartao, pix
from app.services.pagamento.base import ErroPsp
from app.tenancy import ativar_loja

log = logging.getLogger("app.webhooks")

router = APIRouter(prefix="/webhooks", tags=["webhooks"])

MAX_TXIDS = 50


async def _receber(psp: str, loja_slug: str, request: Request, db: AsyncSession) -> dict[str, Any]:
    loja = await db.scalar(select(Loja).where(Loja.slug == loja_slug.lower(), Loja.ativo.is_(True)))
    cfg = pix.config_pix(loja) if loja else None
    if loja is None or cfg["modo"] != "psp" or cfg["psp"] != psp:
        raise ErroApi("nao_encontrado", "Webhook não encontrado.", 404)
    await ativar_loja(db, loja.id)
    corpo = await request.body()
    try:
        txids = await pix.provider_da_loja(loja).validar_webhook(request, corpo)
    except ErroPsp as e:
        log.warning("webhook_pix_recusado", extra={"loja_id": str(loja.id), "erro": str(e)})
        raise ErroApi("webhook_invalido", str(e), 401) from None
    resultado = {}
    for txid in dict.fromkeys(txids[:MAX_TXIDS]):
        resultado[txid] = await pix.processar_txid(db, loja, txid)
    log.info("webhook_pix", extra={"loja_id": str(loja.id), "txids": resultado})
    return {"ok": True, "recebidos": len(resultado)}


@router.post("/pix/{psp}/{loja_slug}")
async def webhook_pix(
    psp: str, loja_slug: str, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    return await _receber(psp, loja_slug, request, db)


@router.post("/pix/{psp}/{loja_slug}/pix", include_in_schema=False)
async def webhook_pix_sufixo(
    psp: str, loja_slug: str, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """A Efí acrescenta `/pix` à URL cadastrada."""
    return await _receber(psp, loja_slug, request, db)


# --- Cartão online ----------------------------------------------------------------------


@router.post("/cartao/{psp}/{loja_slug}")
async def webhook_cartao(
    psp: str, loja_slug: str, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Notificação do provedor de cartão: só um gatilho para consultar."""
    loja = await db.scalar(select(Loja).where(Loja.slug == loja_slug.lower(), Loja.ativo.is_(True)))
    cfg = cartao.config_cartao(loja) if loja else None
    if loja is None or not cfg["ativo"] or cfg["psp"] != psp:
        raise ErroApi("nao_encontrado", "Webhook não encontrado.", 404)
    await ativar_loja(db, loja.id)
    corpo = await request.body()
    try:
        refs = await cartao.provider_da_loja(loja).validar_webhook(request, corpo)
    except ErroPsp as e:
        log.warning("webhook_cartao_recusado", extra={"loja_id": str(loja.id), "erro": str(e)})
        raise ErroApi("webhook_invalido", str(e), 401) from None
    resultado = {}
    for ref in dict.fromkeys(refs[:MAX_TXIDS]):
        resultado[ref] = await cartao.processar_referencia(db, loja, ref)
    log.info("webhook_cartao", extra={"loja_id": str(loja.id), "referencias": resultado})
    return {"ok": True, "recebidos": len(resultado)}


# --- Mensalidades das lojas (Pix da plataforma) ---------------------------------------


async def _receber_plataforma(psp: str, request: Request, db: AsyncSession) -> dict[str, Any]:
    cfg = await assinatura.ler_config(db)
    if cfg["pix"]["modo"] != "psp" or cfg["pix"]["psp"] != psp:
        raise ErroApi("nao_encontrado", "Webhook não encontrado.", 404)
    corpo = await request.body()
    try:
        txids = await assinatura.provider(cfg).validar_webhook(request, corpo)
    except ErroPsp as e:
        log.warning("webhook_plataforma_recusado", extra={"erro": str(e)})
        raise ErroApi("webhook_invalido", str(e), 401) from None
    resultado = {}
    for txid in dict.fromkeys(txids[:MAX_TXIDS]):
        resultado[txid] = await assinatura.processar_txid(db, txid)
    log.info("webhook_plataforma", extra={"txids": resultado})
    return {"ok": True, "recebidos": len(resultado)}


@router.post("/pix-plataforma/{psp}")
async def webhook_plataforma(
    psp: str, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    return await _receber_plataforma(psp, request, db)


@router.post("/pix-plataforma/{psp}/pix", include_in_schema=False)
async def webhook_plataforma_sufixo(
    psp: str, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    return await _receber_plataforma(psp, request, db)
