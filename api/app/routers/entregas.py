"""Entregadores e entregas.

- Admin (gerente, dono): cadastro em `/admin/entregadores`.
- Caixa (caixa, gerente, dono): `/caixa/entregas` para passar o pedido ao
  entregador, marcar saída e entrega, e fazer o acerto do dia.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Entregador, Loja
from app.perfis import AREAS
from app.services import entregas
from app.services.fidelidade import normalizar_telefone
from app.tenancy import Principal, db_loja, exigir_perfil

router_admin = APIRouter(prefix="/admin/entregadores", tags=["admin: entregadores"])
router_caixa = APIRouter(prefix="/caixa/entregas", tags=["caixa: entregas"])
admin = exigir_perfil(*AREAS["admin"])
caixa = exigir_perfil(*AREAS["caixa"])


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    assert loja is not None
    return loja


# --- Cadastro ---------------------------------------------------------------------------


class EntregadorEntrada(BaseModel):
    nome: str = Field(min_length=2, max_length=60)
    telefone: str | None = Field(default=None, max_length=20)
    taxa_padrao: Decimal | None = Field(default=None, ge=0, le=9999, decimal_places=2)
    ativo: bool = True

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator("telefone")
    @classmethod
    def _telefone(cls, v: str | None) -> str | None:
        return normalizar_telefone(v) if v else None


async def _salvar(db: AsyncSession, e: Entregador) -> None:
    try:
        await db.flush()
    except IntegrityError as erro:
        raise ErroApi("nome_em_uso", "Já existe um entregador com esse nome.", 409) from erro


@router_admin.get("")
async def listar_entregadores(
    ator: Principal = Depends(caixa), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    linhas = await db.scalars(
        select(Entregador)
        .where(Entregador.loja_id == ator.loja_id)
        .order_by(Entregador.ativo.desc(), func.lower(Entregador.nome))
    )
    return [entregas.saida_entregador(e) for e in linhas]


@router_admin.post("", status_code=201)
async def criar_entregador(
    entrada: EntregadorEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    e = Entregador(loja_id=ator.loja_id, **entrada.model_dump())
    db.add(e)
    await _salvar(db, e)
    await db.commit()
    return entregas.saida_entregador(e)


@router_admin.put("/{entregador_id}")
async def atualizar_entregador(
    entregador_id: uuid.UUID,
    entrada: EntregadorEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    e = await entregas.obter_entregador(db, ator.loja_id, entregador_id)
    for campo, valor in entrada.model_dump().items():
        setattr(e, campo, valor)
    await _salvar(db, e)
    await db.commit()
    return entregas.saida_entregador(e)


# --- Entregas ---------------------------------------------------------------------------


class Atribuicao(BaseModel):
    sessao_id: uuid.UUID
    entregador_id: uuid.UUID
    taxa: Decimal | None = Field(default=None, ge=0, le=9999, decimal_places=2)


class MudancaStatus(BaseModel):
    status: Literal["saiu", "entregue", "cancelada"]


class Acerto(BaseModel):
    entregador_id: uuid.UUID
    dia: date


def _dia(loja: Loja, dia: date | None) -> date:
    return dia or entregas.hoje(loja)


@router_caixa.get("")
async def listar(
    dia: date | None = Query(default=None),
    ator: Principal = Depends(caixa),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    return await entregas.do_dia(db, loja, _dia(loja, dia))


@router_caixa.post("", status_code=201)
async def atribuir(
    entrada: Atribuicao, ator: Principal = Depends(caixa), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    e = await entregas.atribuir(
        db,
        loja,
        sessao_id=entrada.sessao_id,
        entregador_id=entrada.entregador_id,
        taxa=entrada.taxa,
        usuario_id=ator.usuario_id,
    )
    await db.commit()
    entregador = await entregas.obter_entregador(db, loja.id, e.entregador_id)
    return entregas.saida(e, entregador, None)


@router_caixa.post("/{entrega_id}/status")
async def mudar_status(
    entrega_id: uuid.UUID,
    entrada: MudancaStatus,
    ator: Principal = Depends(caixa),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    e = await entregas.obter(db, loja.id, entrega_id)
    await entregas.mudar_status(db, loja, e, entrada.status, ator.usuario_id)
    await db.commit()
    entregador = await entregas.obter_entregador(db, loja.id, e.entregador_id)
    return entregas.saida(e, entregador, None)


@router_caixa.get("/acerto")
async def ver_acerto(
    dia: date | None = Query(default=None),
    ator: Principal = Depends(caixa),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    d = _dia(loja, dia)
    return {"dia": d.isoformat(), "entregadores": await entregas.acerto(db, loja, d)}


@router_caixa.post("/acerto")
async def acertar(
    entrada: Acerto, ator: Principal = Depends(caixa), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    resultado = await entregas.acertar(
        db, loja, entregador_id=entrada.entregador_id, dia=entrada.dia, usuario_id=ator.usuario_id
    )
    await db.commit()
    return resultado
