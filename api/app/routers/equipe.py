"""Equipe: ponto de cada funcionário e rodízio na mesa.

- `/ponto` (qualquer perfil da loja): ver a situação de hoje e marcar entrada
  ou saída do próprio ponto.
- `/atendente/rodizios`, `/atendente/pontos/{id}/rodizio` e
  `/atendente/sessoes/{id}/rodizio` (atendente, caixa, gerente e dono): pôr a
  mesa no rodízio, mudar as pessoas ou tirar do rodízio.
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, PontoAtendimento, Rodizio
from app.perfis import AREAS
from app.services import ponto
from app.services import rodizio as svc_rodizio
from app.services.atendimento import obter_sessao
from app.services.pedido import sessao_saida
from app.services.sessao import sessao_ativa_do_ponto
from app.tenancy import Principal, db_loja, exigir_perfil

router_ponto = APIRouter(prefix="/ponto", tags=["equipe: ponto"])
router_rodizio = APIRouter(prefix="/atendente", tags=["atendente: rodízio"])
equipe = exigir_perfil(*AREAS["painel"])
salao = exigir_perfil(*AREAS["atendente"])


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


# --- Ponto ------------------------------------------------------------------------------


class MarcarPonto(BaseModel):
    # O que a tela mostrava; se mudou (outra aba), o servidor recusa.
    tipo: Literal["entrada", "saida"] | None = None


@router_ponto.get("")
async def meu_ponto(
    ator: Principal = Depends(equipe), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return await ponto.situacao(db, await _loja(db, ator), ator.usuario_id)


@router_ponto.post("", status_code=201)
async def marcar_ponto(
    entrada: MarcarPonto, ator: Principal = Depends(equipe), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    r = await ponto.marcar(db, loja, ator.usuario_id, entrada.tipo)
    await db.commit()
    return {
        "registro": ponto.saida(r, loja.fuso),
        **await ponto.situacao(db, loja, ator.usuario_id),
    }


# --- Rodízio na mesa ------------------------------------------------------------------


class RodizioMesa(BaseModel):
    # Vazio tira a mesa do rodízio.
    rodizio_id: uuid.UUID | None
    adultos: int = Field(default=0, ge=0, le=99)
    criancas: int = Field(default=0, ge=0, le=99)


@router_rodizio.get("/rodizios")
async def rodizios_ativos(
    ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    linhas = await db.scalars(
        select(Rodizio)
        .where(Rodizio.loja_id == ator.loja_id, Rodizio.ativo.is_(True))
        .order_by(func.lower(Rodizio.nome))
    )
    return [svc_rodizio.saida(r) for r in linhas]


async def _ponto(db: AsyncSession, loja_id: uuid.UUID, ponto_id: uuid.UUID) -> PontoAtendimento:
    p = await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.loja_id == loja_id, PontoAtendimento.id == ponto_id
        )
    )
    if p is None:
        raise ErroApi("nao_encontrado", "Ponto de atendimento não encontrado.", 404)
    return p


@router_rodizio.post("/pontos/{ponto_id}/rodizio")
async def rodizio_na_mesa(
    ponto_id: uuid.UUID,
    entrada: RodizioMesa,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Põe a mesa no rodízio (abre a conta se ainda não houver)."""
    loja = await _loja(db, ator)
    p = await _ponto(db, loja.id, ponto_id)
    sessao = await svc_rodizio.definir(
        db,
        loja=loja,
        ponto=p,
        sessao=await sessao_ativa_do_ponto(db, p),
        rodizio_id=entrada.rodizio_id,
        adultos=entrada.adultos,
        criancas=entrada.criancas,
        usuario_id=ator.usuario_id,
    )
    return (await sessao_saida(db, sessao)).model_dump(mode="json")


@router_rodizio.put("/sessoes/{sessao_id}/rodizio")
async def rodizio_da_conta(
    sessao_id: uuid.UUID,
    entrada: RodizioMesa,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    sessao = await obter_sessao(db, loja.id, sessao_id)
    p = await _ponto(db, loja.id, sessao.ponto_id)
    sessao = await svc_rodizio.definir(
        db,
        loja=loja,
        ponto=p,
        sessao=sessao,
        rodizio_id=entrada.rodizio_id,
        adultos=entrada.adultos,
        criancas=entrada.criancas,
        usuario_id=ator.usuario_id,
    )
    return (await sessao_saida(db, sessao)).model_dump(mode="json")
