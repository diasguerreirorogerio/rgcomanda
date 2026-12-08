"""Atendente (salão). Nesta fase: chamados de garçom e de conta.
Mesas, lançamento de pedido e confirmação entram na Fase 6."""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Chamado, PontoAtendimento, Sessao
from app.perfis import AREAS
from app.services.chamados import atender_chamado
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/atendente", tags=["atendente"])
salao = exigir_perfil(*AREAS["atendente"])


class ChamadoAtualizar(BaseModel):
    status: Literal["atendido"]


def _saida(c: Chamado, ponto: PontoAtendimento) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "tipo": c.tipo,
        "status": c.status,
        "sessao_id": str(c.sessao_id),
        "ponto": {"tipo": ponto.tipo, "identificador": ponto.identificador},
        "criado_em": c.criado_em.isoformat(),
        "atendido_em": c.atendido_em.isoformat() if c.atendido_em else None,
    }


def _consulta(loja_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return (
        select(Chamado, PontoAtendimento)
        .join(Sessao, and_(Sessao.loja_id == Chamado.loja_id, Sessao.id == Chamado.sessao_id))
        .join(
            PontoAtendimento,
            and_(
                PontoAtendimento.loja_id == Sessao.loja_id,
                PontoAtendimento.id == Sessao.ponto_id,
            ),
        )
        .where(Chamado.loja_id == loja_id)
    )


@router.get("/chamados")
async def listar_chamados(
    ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    """Chamados em aberto, mais antigos primeiro."""
    linhas = await db.execute(
        _consulta(ator.loja_id).where(Chamado.status == "aberto").order_by(Chamado.criado_em)
    )
    return [_saida(c, p) for c, p in linhas.all()]


@router.patch("/chamados/{chamado_id}")
async def atualizar_chamado(
    chamado_id: uuid.UUID,
    entrada: ChamadoAtualizar,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    linha = (await db.execute(_consulta(ator.loja_id).where(Chamado.id == chamado_id))).first()
    if linha is None:
        raise ErroApi("nao_encontrado", "Chamado não encontrado.", 404)
    chamado, ponto = linha
    await atender_chamado(db, chamado=chamado, usuario_id=ator.usuario_id)
    return _saida(chamado, ponto)
