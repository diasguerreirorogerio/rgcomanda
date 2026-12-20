"""Balança por quilo e etiquetas de produção.

- Agente local (token da impressora): `POST /impressao/balanca` manda o peso
  lido; `GET /impressao/etiquetas` e `POST /impressao/etiquetas/confirmar`
  imprimem as etiquetas na térmica.
- Equipe: `GET /atendente/balanca` (atendente e caixa, ao lançar produto por kg)
  e `/painel/etiquetas` (cozinha e demais perfis do painel).
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Etiqueta, Impressora, Loja, Produto
from app.perfis import AREAS
from app.routers.impressao import _agente
from app.services import balanca, etiquetas
from app.tenancy import Principal, db_loja, exigir_perfil

router_agente = APIRouter(prefix="/impressao", tags=["impressão (agente local)"])
router_equipe = APIRouter(tags=["balança e etiquetas"])
salao = exigir_perfil(*AREAS["atendente"])
painel = exigir_perfil(*AREAS["painel"])


# --- Balança ----------------------------------------------------------------------------


class Leitura(BaseModel):
    peso_kg: Decimal = Field(ge=0, le=300)
    estavel: bool = True
    balanca: str = Field(default="Balança", max_length=40)


@router_agente.post("/balanca")
async def receber_peso(
    leitura: Leitura,
    contexto: tuple[Impressora, Loja, AsyncSession] = Depends(_agente),
) -> dict[str, Any]:
    impressora, loja, db = contexto
    await db.commit()
    return await balanca.gravar(
        loja.id,
        peso_kg=leitura.peso_kg,
        estavel=leitura.estavel,
        balanca=leitura.balanca,
        impressora=impressora.nome,
    )


@router_equipe.get("/atendente/balanca")
async def ler_balanca(ator: Principal = Depends(salao)) -> dict[str, Any]:
    return await balanca.ultima(ator.loja_id)  # type: ignore[arg-type]


# --- Etiquetas: equipe ------------------------------------------------------------------


class EtiquetaEntrada(BaseModel):
    produto_id: uuid.UUID | None = None
    insumo_id: uuid.UUID | None = None
    nome: str | None = Field(default=None, max_length=80)
    preparado_em: datetime | None = None
    validade_horas: int | None = Field(default=None, ge=1, le=24 * 90)
    conservacao: str | None = Field(default=None, max_length=40)
    lote: str | None = Field(default=None, max_length=30)
    copias: int = Field(default=1, ge=1, le=50)
    impressora_id: uuid.UUID | None = None
    # True: a tela imprime no navegador e a etiqueta já nasce "impressa".
    no_navegador: bool = False


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


@router_equipe.get("/painel/etiquetas")
async def listar_etiquetas(
    limite: int = Query(default=50, ge=1, le=200),
    ator: Principal = Depends(painel),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    lista = await db.scalars(
        select(Etiqueta)
        .where(Etiqueta.loja_id == loja.id)
        .order_by(Etiqueta.criado_em.desc())
        .limit(limite)
    )
    impressoras = await db.scalars(
        select(Impressora)
        .where(Impressora.loja_id == loja.id, Impressora.ativo.is_(True))
        .order_by(Impressora.nome)
    )
    produtos = await db.execute(
        select(Produto.id, Produto.nome, Produto.validade_horas)
        .where(Produto.loja_id == loja.id)
        .order_by(Produto.nome)
    )
    return {
        "loja": loja.nome,
        "etiquetas": [etiquetas.saida(e, loja.fuso) for e in lista],
        "impressoras": [{"id": str(i.id), "nome": i.nome} for i in impressoras],
        "produtos": [{"id": str(i), "nome": n, "validade_horas": v} for i, n, v in produtos.all()],
    }


@router_equipe.post("/painel/etiquetas", status_code=201)
async def criar_etiqueta(
    entrada: EtiquetaEntrada, ator: Principal = Depends(painel), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    e = await etiquetas.criar(
        db,
        loja,
        responsavel=ator.nome,
        usuario_id=ator.usuario_id,
        **entrada.model_dump(),
    )
    await db.commit()
    return {**etiquetas.saida(e, loja.fuso), "loja": loja.nome}


@router_equipe.post("/painel/etiquetas/{etiqueta_id}/reimprimir")
async def reimprimir_etiqueta(
    etiqueta_id: uuid.UUID,
    ator: Principal = Depends(painel),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    e = await db.scalar(
        select(Etiqueta).where(Etiqueta.loja_id == loja.id, Etiqueta.id == etiqueta_id)
    )
    if e is None:
        raise ErroApi("nao_encontrado", "Etiqueta não encontrada.", 404)
    e.status = "pendente"
    e.impressa_em = None
    # Volta para a mesma impressora (ou para qualquer uma, se era do navegador).
    await db.commit()
    return etiquetas.saida(e, loja.fuso)


# --- Etiquetas: agente ------------------------------------------------------------------


class ConfirmaEtiquetas(BaseModel):
    etiquetas: list[uuid.UUID] = Field(max_length=100)


@router_agente.get("/etiquetas")
async def etiquetas_pendentes(
    contexto: tuple[Impressora, Loja, AsyncSession] = Depends(_agente),
) -> dict[str, Any]:
    impressora, loja, db = contexto
    lista = await etiquetas.pendentes_do_agente(db, loja, impressora)
    corpo = {
        "loja": loja.nome,
        "colunas": impressora.colunas,
        "etiquetas": [etiquetas.saida(e, loja.fuso) for e in lista],
    }
    await db.commit()
    return corpo


@router_agente.post("/etiquetas/confirmar")
async def confirmar_etiquetas(
    entrada: ConfirmaEtiquetas,
    contexto: tuple[Impressora, Loja, AsyncSession] = Depends(_agente),
) -> dict[str, int]:
    impressora, loja, db = contexto
    n = await etiquetas.confirmar(db, loja, impressora, set(entrada.etiquetas))
    await db.commit()
    return {"confirmadas": n}
