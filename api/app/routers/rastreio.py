"""Rastreio da entrega (sem login, pelos links secretos).

- Cliente: `GET /publico/rastreio/{token}`.
- Entregador: `GET /publico/entregador/{token}`, `POST .../saiu`,
  `POST .../entregue` e `POST .../posicao`.
"""

from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.erros import ErroApi
from app.models import Entrega, Loja
from app.ratelimit import limitar
from app.services import entregas, rastreio
from app.services.eventos import publicar
from app.tenancy import ativar_loja

router = APIRouter(prefix="/publico", tags=["público: rastreio da entrega"])


def _ip(request: Request) -> str:
    return request.client.host if request.client else "desconhecido"


async def _do_cliente(db: AsyncSession, token: str) -> tuple[Entrega, Loja]:
    e, loja = await rastreio.por_rastreio(db, token)
    await ativar_loja(db, loja.id)
    e = await db.scalar(select(Entrega).where(Entrega.id == e.id))
    return e, loja


async def _do_entregador(db: AsyncSession, token: str) -> tuple[Entrega, Loja]:
    e, loja = await rastreio.por_entregador(db, token)
    await ativar_loja(db, loja.id)
    e = await db.scalar(select(Entrega).where(Entrega.id == e.id).with_for_update())
    return e, loja


@router.get("/rastreio/{token}")
async def acompanhar(
    token: str, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    await limitar(f"rastreio:ip:{_ip(request)}", 120)
    e, loja = await _do_cliente(db, token)
    return await rastreio.visao_cliente(db, e, loja)


@router.get("/entregador/{token}")
async def ver_entrega(
    token: str, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    await limitar(f"entregador:ip:{_ip(request)}", 120)
    e, loja = await _do_entregador(db, token)
    corpo = await rastreio.visao_entregador(db, e, loja)
    await db.commit()
    return corpo


async def _mudar(db: AsyncSession, token: str, novo: str) -> dict[str, Any]:
    e, loja = await _do_entregador(db, token)
    if e.status == novo:
        corpo = await rastreio.visao_entregador(db, e, loja)
        await db.commit()
        return corpo
    await entregas.mudar_status(db, loja, e, novo, None)
    await db.commit()
    await publicar(loja.id, "entrega.atualizada", entrega_id=e.id, status=e.status)
    return await rastreio.visao_entregador(db, e, loja)


@router.post("/entregador/{token}/saiu")
async def saiu(token: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _mudar(db, token, "saiu")


@router.post("/entregador/{token}/entregue")
async def entregue(token: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await _mudar(db, token, "entregue")


class Posicao(BaseModel):
    lat: Decimal = Field(ge=-90, le=90)
    lng: Decimal = Field(ge=-180, le=180)
    precisao_m: int | None = Field(default=None, ge=0, le=100000)


@router.post("/entregador/{token}/posicao")
async def posicao(
    token: str, entrada: Posicao, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    await limitar(f"entregador:posicao:{token[:12]}", 30)  # um envio a cada 2 s basta
    e, _ = await _do_entregador(db, token)
    if e.status in ("entregue", "cancelada"):
        raise ErroApi("entrega_encerrada", "Esta entrega já terminou.", 409)
    rastreio.gravar_posicao(e, entrada.lat, entrada.lng, entrada.precisao_m)
    await db.commit()
    return {"ok": True, "posicao_em": e.posicao_em.isoformat()}
