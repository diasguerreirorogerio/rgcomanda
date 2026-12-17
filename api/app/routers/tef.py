"""TEF: cobrança na maquininha a partir do caixa, e a ponte com o agente local.

- Caixa: `POST /caixa/sessoes/{id}/tef` cria a cobrança; a tela acompanha em
  `GET /caixa/tef/{id}` (ou pelo evento `tef.atualizada`) e pode cancelar
  enquanto a maquininha não pegou.
- Agente (`Authorization: Bearer rgt_...`): `GET /tef/agente/proxima` e
  `POST /tef/agente/{id}/resultado`.
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.erros import ErroApi
from app.models import Loja, TransacaoTef
from app.perfis import AREAS
from app.ratelimit import limitar
from app.routers.caixa import _conta, _loja
from app.schemas.comum import Dinheiro
from app.services import tef
from app.services.atendimento import obter_sessao
from app.tenancy import Principal, ativar_loja, db_loja, exigir_perfil

router_caixa = APIRouter(prefix="/caixa", tags=["caixa"])
router_agente = APIRouter(prefix="/tef/agente", tags=["TEF (agente local)"])

operador = exigir_perfil(*AREAS["caixa"])


class Cobranca(BaseModel):
    metodo: Literal["credito", "debito"]
    valor: Dinheiro
    parcelas: int = Field(default=1, ge=1, le=12)


async def _resposta(db: AsyncSession, ator: Principal, tx: TransacaoTef) -> dict[str, Any]:
    sessao = await obter_sessao(db, ator.loja_id, tx.sessao_id)
    return {**tef.saida(tx), "conta": await _conta(db, sessao)}


@router_caixa.post("/sessoes/{sessao_id}/tef", status_code=201)
async def cobrar(
    sessao_id: uuid.UUID,
    entrada: Cobranca,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    tx = await tef.iniciar(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        metodo=entrada.metodo,
        valor=entrada.valor,
        parcelas=entrada.parcelas,
        usuario_id=ator.usuario_id,
    )
    return await _resposta(db, ator, tx)


async def _tx(db: AsyncSession, ator: Principal, tx_id: uuid.UUID) -> TransacaoTef:
    tx = await db.scalar(
        select(TransacaoTef).where(TransacaoTef.loja_id == ator.loja_id, TransacaoTef.id == tx_id)
    )
    if tx is None:
        raise ErroApi("nao_encontrado", "Cobrança não encontrada.", 404)
    return tx


@router_caixa.get("/tef/{tx_id}")
async def acompanhar(
    tx_id: uuid.UUID, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return await _resposta(db, ator, await _tx(db, ator, tx_id))


@router_caixa.post("/tef/{tx_id}/cancelar")
async def cancelar(
    tx_id: uuid.UUID, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    tx = await tef.cancelar(db, await _loja(db, ator), tx_id, ator.usuario_id)
    return await _resposta(db, ator, tx)


# --- Agente -------------------------------------------------------------------------


async def _agente(
    request: Request,
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(default=None),
) -> tuple[Loja, AsyncSession]:
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token.startswith(tef.PREFIXO_TOKEN) or len(token) > 100:
        raise ErroApi("token_invalido", "Token do agente TEF inválido.", 401)
    ip = request.client.host if request.client else "?"
    await limitar(f"tef:ip:{ip}", 240)
    loja = await db.scalar(
        select(Loja).where(Loja.config["tef"]["token_hash"].astext == tef.hash_token(token))
    )
    if loja is None or not loja.ativo or tef.config_tef(loja)["modo"] != "agente":
        raise ErroApi("token_invalido", "Token do agente TEF inválido ou desligado.", 401)
    await ativar_loja(db, loja.id)
    return loja, db


@router_agente.get("/proxima")
async def proxima(contexto: tuple[Loja, AsyncSession] = Depends(_agente)) -> dict[str, Any]:
    """A cobrança que o pinpad deve fazer agora (ou `null`)."""
    loja, db = contexto
    tx = await tef.proxima(db, loja)
    return {"transacao": tef.saida(tx) if tx else None}


class Resultado(BaseModel):
    aprovada: bool
    nsu: str | None = Field(default=None, max_length=40)
    autorizacao: str | None = Field(default=None, max_length=40)
    bandeira: str | None = Field(default=None, max_length=30)
    mensagem: str | None = Field(default=None, max_length=300)
    comprovante: str | None = Field(default=None, max_length=8000)


@router_agente.post("/{tx_id}/resultado")
async def resultado(
    tx_id: uuid.UUID,
    entrada: Resultado,
    contexto: tuple[Loja, AsyncSession] = Depends(_agente),
) -> dict[str, Any]:
    loja, db = contexto
    tx = await tef._travar(db, loja.id, tx_id)
    await tef.concluir(db, loja, tx, **entrada.model_dump())
    return tef.saida(tx)
