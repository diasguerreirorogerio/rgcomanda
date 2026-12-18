"""Reserva de mesa.

- Cliente (sem login): `/publico/lojas/{slug}/reservas` pelo link `/r/<slug>`,
  e `/publico/reservas/{token}` para ver ou cancelar a própria reserva.
- Equipe (atendente, caixa, gerente, dono): `/atendente/reservas`.
- Admin: `/admin/reservas/config`.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.erros import ErroApi
from app.models import Loja, PontoAtendimento, Reserva
from app.perfis import AREAS
from app.ratelimit import limitar
from app.services import reservas
from app.tenancy import Principal, ativar_loja, db_loja, exigir_perfil

router_publico = APIRouter(prefix="/publico", tags=["público: reservas"])
router_equipe = APIRouter(prefix="/atendente/reservas", tags=["atendente: reservas"])
router_admin = APIRouter(prefix="/admin/reservas", tags=["admin: reservas"])
salao = exigir_perfil(*AREAS["atendente"])
admin = exigir_perfil(*AREAS["admin"])


def _ip(request: Request) -> str:
    return request.client.host if request.client else "desconhecido"


async def _loja_por_slug(db: AsyncSession, slug: str) -> Loja:
    loja = await db.scalar(select(Loja).where(Loja.slug == slug.lower(), Loja.ativo.is_(True)))
    if loja is None:
        raise ErroApi("loja_nao_encontrada", "Loja não encontrada.", 404)
    await ativar_loja(db, loja.id)
    return loja


def _link(token: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/reserva/{token}"


# --- Cliente ----------------------------------------------------------------------------


class ReservaCliente(BaseModel):
    nome: str = Field(min_length=2, max_length=60)
    telefone: str = Field(min_length=10, max_length=20)
    pessoas: int = Field(ge=1, le=99)
    inicio: datetime
    observacao: str | None = Field(default=None, max_length=300)


@router_publico.get("/lojas/{slug}/reservas")
async def ver_reservas_da_loja(slug: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    loja = await _loja_por_slug(db, slug)
    dados = reservas.publico(loja)
    if not dados["ativo"]:
        raise ErroApi("reservas_desligadas", "Esta loja não recebe reservas pelo link.", 404)
    return dados


@router_publico.post("/lojas/{slug}/reservas", status_code=201)
async def reservar(
    slug: str, entrada: ReservaCliente, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    loja = await _loja_por_slug(db, slug)
    await limitar(f"reserva:ip:{_ip(request)}", 5)
    await limitar(f"reserva:loja:{loja.id}", 60)
    r = await reservas.criar(
        db,
        loja,
        nome=entrada.nome,
        telefone=entrada.telefone,
        pessoas=entrada.pessoas,
        inicio=entrada.inicio,
        observacao=entrada.observacao,
        origem="link",
    )
    await db.commit()
    await reservas.avisar(loja.id, r)
    return {**reservas.saida(r, completo=False), "token": r.token, "link": _link(r.token)}


async def _do_token(db: AsyncSession, token: str) -> tuple[Reserva, Loja, PontoAtendimento | None]:
    r, loja = await reservas.por_token(db, token)
    await ativar_loja(db, loja.id)
    ponto = (
        await db.scalar(
            select(PontoAtendimento).where(
                PontoAtendimento.loja_id == loja.id, PontoAtendimento.id == r.ponto_id
            )
        )
        if r.ponto_id
        else None
    )
    return r, loja, ponto


@router_publico.get("/reservas/{token}")
async def ver_minha_reserva(token: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    r, loja, ponto = await _do_token(db, token)
    return {
        **reservas.saida(r, ponto, completo=False),
        "loja": {"nome": loja.nome, "slug": loja.slug, "fuso": loja.fuso},
    }


@router_publico.post("/reservas/{token}/cancelar")
async def cancelar_minha_reserva(
    token: str, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    await limitar(f"reserva:cancelar:{_ip(request)}", 10)
    r, loja, ponto = await _do_token(db, token)
    if r.status not in reservas.ATIVAS:
        raise ErroApi("reserva_encerrada", "Esta reserva não pode mais ser cancelada.", 409)
    await reservas.atualizar(db, loja, r, usuario_id=None, status="cancelada")
    await db.commit()
    await reservas.avisar(loja.id, r)
    return reservas.saida(r, ponto, completo=False)


# --- Equipe -----------------------------------------------------------------------------


class ReservaEquipe(BaseModel):
    nome: str = Field(min_length=2, max_length=60)
    telefone: str = Field(min_length=10, max_length=20)
    pessoas: int = Field(ge=1, le=99)
    inicio: datetime
    duracao_min: int | None = Field(default=None, ge=15, le=600)
    ponto_id: uuid.UUID | None = None
    observacao: str | None = Field(default=None, max_length=300)


class ReservaAtualizar(BaseModel):
    status: Literal["pendente", "confirmada", "chegou", "cancelada", "nao_veio"] | None = None
    # Enviar `ponto_id` (mesmo nulo) troca a mesa; não enviar mantém.
    ponto_id: uuid.UUID | None = None
    inicio: datetime | None = None
    pessoas: int | None = Field(default=None, ge=1, le=99)
    observacao: str | None = Field(default=None, max_length=300)


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


@router_equipe.get("")
async def listar(
    dia: date | None = Query(default=None, description="Dia no fuso da loja (padrão: hoje)"),
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    dia = dia or datetime.now(UTC).astimezone(ZoneInfo(loja.fuso)).date()
    linhas = await reservas.do_dia(db, loja, dia)
    return {
        "dia": dia.isoformat(),
        "ativo": reservas.config_reservas(loja)["ativo"],
        "reservas": [reservas.saida(r, p) for r, p in linhas],
    }


@router_equipe.post("", status_code=201)
async def criar(
    entrada: ReservaEquipe, ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    r = await reservas.criar(
        db,
        loja,
        nome=entrada.nome,
        telefone=entrada.telefone,
        pessoas=entrada.pessoas,
        inicio=entrada.inicio,
        observacao=entrada.observacao,
        origem="equipe",
        ponto_id=entrada.ponto_id,
        duracao_min=entrada.duracao_min,
        usuario_id=ator.usuario_id,
    )
    await db.commit()
    await reservas.avisar(loja.id, r)
    ponto = await db.get(PontoAtendimento, r.ponto_id) if r.ponto_id else None
    return {**reservas.saida(r, ponto), "link": _link(r.token)}


@router_equipe.patch("/{reserva_id}")
async def atualizar(
    reserva_id: uuid.UUID,
    entrada: ReservaAtualizar,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    r = await db.scalar(
        select(Reserva)
        .where(Reserva.loja_id == loja.id, Reserva.id == reserva_id)
        .with_for_update()
    )
    if r is None:
        raise ErroApi("nao_encontrado", "Reserva não encontrada.", 404)
    await reservas.atualizar(
        db,
        loja,
        r,
        usuario_id=ator.usuario_id,
        status=entrada.status,
        mudar_mesa="ponto_id" in entrada.model_fields_set,
        ponto_id=entrada.ponto_id,
        inicio=entrada.inicio,
        pessoas=entrada.pessoas,
        observacao=entrada.observacao,
    )
    await db.commit()
    await reservas.avisar(loja.id, r)
    ponto = await db.get(PontoAtendimento, r.ponto_id) if r.ponto_id else None
    return reservas.saida(r, ponto)


# --- Admin ------------------------------------------------------------------------------


class ConfigReservas(BaseModel):
    ativo: bool
    confirmacao: Literal["manual", "automatica"] = "manual"
    antecedencia_min: int = Field(default=60, ge=0, le=7 * 24 * 60)
    dias_max: int = Field(default=30, ge=1, le=180)
    max_pessoas: int = Field(default=12, ge=1, le=99)
    duracao_min: int = Field(default=120, ge=15, le=600)
    aviso_min: int = Field(default=60, ge=0, le=24 * 60)
    tolerancia_min: int = Field(default=20, ge=0, le=180)


def _config_saida(loja: Loja) -> dict[str, Any]:
    base = get_settings().public_base_url.rstrip("/")
    return {
        **ConfigReservas.model_validate(reservas.config_reservas(loja)).model_dump(),
        "link": f"{base}/r/{loja.slug}",
    }


@router_admin.get("/config")
async def ver_config(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _config_saida(await _loja(db, ator))


@router_admin.put("/config")
async def salvar_config(
    entrada: ConfigReservas, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await db.scalar(select(Loja).where(Loja.id == ator.loja_id).with_for_update())
    loja.config = {**(loja.config or {}), "reservas": entrada.model_dump()}
    await db.commit()
    await db.refresh(loja)
    return _config_saida(loja)
