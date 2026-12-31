"""Fiado: `/caixa/fiado` (vender e receber) e `/admin/fiado` (cadastro, limite,
extrato e ajuste)."""

import uuid
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import ClienteFiado, Loja, MovimentoFiado, Usuario
from app.perfis import AREAS
from app.schemas.comum import Dinheiro
from app.services import fiado
from app.services.caixa import NOME_METODO
from app.services.eventos import registrar
from app.services.fidelidade import normalizar_telefone
from app.tenancy import Principal, db_loja, exigir_perfil

router_caixa = APIRouter(prefix="/caixa", tags=["caixa: fiado"])
router_admin = APIRouter(prefix="/admin/fiado", tags=["admin: fiado"])
operador = exigir_perfil(*AREAS["caixa"])
admin = exigir_perfil(*AREAS["admin"])


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


async def _clientes(db: AsyncSession, loja_id: uuid.UUID) -> list[ClienteFiado]:
    return list(
        await db.scalars(
            select(ClienteFiado)
            .where(ClienteFiado.loja_id == loja_id, ClienteFiado.excluido.is_(False))
            .order_by(func.lower(ClienteFiado.nome), ClienteFiado.criado_em)
        )
    )


def _resumo(c: ClienteFiado) -> dict[str, Any]:
    livre = fiado.disponivel(c)
    return {
        "id": str(c.id),
        "nome": c.nome,
        "saldo": str(c.saldo),
        "limite": None if c.limite is None else str(c.limite),
        "disponivel": None if livre is None else str(livre),
        "ativo": c.ativo,
    }


# --- Caixa ------------------------------------------------------------------------------


class CompraFiado(BaseModel):
    cliente_id: uuid.UUID
    valor: Dinheiro | None = None


class Recebimento(BaseModel):
    valor: Dinheiro
    metodo: Literal["dinheiro", "pix_balcao", "credito", "debito", "outro"]
    # A dívida que estava na tela: evita receber duas vezes por toque repetido.
    saldo: Dinheiro


@router_caixa.get("/fiado")
async def clientes_no_caixa(
    ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    """Quem pode comprar fiado e quem ainda deve (sem telefone nem observação)."""
    return [_resumo(c) for c in await _clientes(db, ator.loja_id) if c.ativo or c.saldo > 0]


@router_caixa.post("/sessoes/{sessao_id}/fiado", status_code=201)
async def vender_fiado(
    sessao_id: uuid.UUID,
    entrada: CompraFiado,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    pag = await fiado.comprar(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        cliente_id=entrada.cliente_id,
        valor=entrada.valor,
        usuario_id=ator.usuario_id,
    )
    c = await fiado.obter(db, ator.loja_id, entrada.cliente_id)
    return {"pagamento_id": str(pag.id), "valor": str(pag.valor), "cliente": _resumo(c)}


@router_caixa.post("/fiado/{cliente_id}/receber")
async def receber(
    cliente_id: uuid.UUID,
    entrada: Recebimento,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    c = await fiado.receber(
        db,
        loja=await _loja(db, ator),
        cliente_id=cliente_id,
        valor=entrada.valor,
        metodo=entrada.metodo,
        saldo_visto=entrada.saldo,
        usuario_id=ator.usuario_id,
    )
    return _resumo(c)


# --- Admin ------------------------------------------------------------------------------


class ClienteEntrada(BaseModel):
    nome: str = Field(max_length=80)
    telefone: str | None = Field(default=None, max_length=20)
    observacao: str | None = Field(default=None, max_length=200)
    limite: Dinheiro | None = None
    ativo: bool = True

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2:
            raise ValueError("Informe o nome do cliente.")
        return v


class Ajuste(BaseModel):
    saldo: Dinheiro
    motivo: str = Field(max_length=200)

    @field_validator("motivo")
    @classmethod
    def _motivo(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("Informe o motivo.")
        return v


def _campos(e: ClienteEntrada) -> dict[str, Any]:
    return {
        "nome": e.nome,
        "telefone": normalizar_telefone(e.telefone) if (e.telefone or "").strip() else None,
        "observacao": (e.observacao or "").strip() or None,
        "limite": e.limite,
        "ativo": e.ativo,
    }


def _completo(c: ClienteFiado, ultimos: dict[str, Any]) -> dict[str, Any]:
    return {
        **_resumo(c),
        "telefone": c.telefone,
        "observacao": c.observacao,
        "ultima_compra_em": ultimos.get("compra"),
        "ultimo_pagamento_em": ultimos.get("recebimento"),
    }


async def _ultimos(db: AsyncSession, loja_id: uuid.UUID) -> dict[uuid.UUID, dict[str, Any]]:
    ultimos: dict[uuid.UUID, dict[str, Any]] = {}
    for cid, tipo, quando in await db.execute(
        select(MovimentoFiado.cliente_id, MovimentoFiado.tipo, func.max(MovimentoFiado.criado_em))
        .where(
            MovimentoFiado.loja_id == loja_id, MovimentoFiado.tipo.in_(("compra", "recebimento"))
        )
        .group_by(MovimentoFiado.cliente_id, MovimentoFiado.tipo)
    ):
        ultimos.setdefault(cid, {})[tipo] = quando.isoformat()
    return ultimos


@router_admin.get("")
async def listar(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    clientes = await _clientes(db, ator.loja_id)
    ultimos = await _ultimos(db, ator.loja_id)
    return {
        "a_receber": str(sum((c.saldo for c in clientes), Decimal("0.00"))),
        "clientes": [_completo(c, ultimos.get(c.id, {})) for c in clientes],
    }


@router_admin.post("", status_code=201)
async def cadastrar(
    entrada: ClienteEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    c = ClienteFiado(loja_id=ator.loja_id, saldo=Decimal("0.00"), **_campos(entrada))
    db.add(c)
    await db.commit()
    return _completo(c, {})


@router_admin.put("/{cliente_id}")
async def editar(
    cliente_id: uuid.UUID,
    entrada: ClienteEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    c = await fiado.obter(db, ator.loja_id, cliente_id, travar=True)
    antes = c.limite
    for campo, valor in _campos(entrada).items():
        setattr(c, campo, valor)
    if antes != c.limite:
        registrar(
            db,
            ator.loja_id,
            "fiado.limite",
            ref_tabela="cliente_fiado",
            ref_id=c.id,
            usuario_id=ator.usuario_id,
            dados={k: str(v) for k, v in (("de", antes), ("para", c.limite)) if v is not None},
        )
    await db.commit()
    return _completo(c, (await _ultimos(db, ator.loja_id)).get(c.id, {}))


@router_admin.delete("/{cliente_id}", status_code=204)
async def excluir(
    cliente_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> None:
    await fiado.excluir(
        db, loja=await _loja(db, ator), cliente_id=cliente_id, usuario_id=ator.usuario_id
    )


@router_admin.post("/{cliente_id}/ajuste")
async def ajustar(
    cliente_id: uuid.UUID,
    entrada: Ajuste,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    c = await fiado.ajustar(
        db,
        loja=await _loja(db, ator),
        cliente_id=cliente_id,
        novo_saldo=entrada.saldo,
        motivo=entrada.motivo,
        usuario_id=ator.usuario_id,
    )
    return _completo(c, (await _ultimos(db, ator.loja_id)).get(c.id, {}))


@router_admin.get("/{cliente_id}/movimentos")
async def extrato(
    cliente_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    """Os 200 lançamentos mais novos."""
    await fiado.obter(db, ator.loja_id, cliente_id)
    linhas = await db.execute(
        select(MovimentoFiado, Usuario.nome)
        .outerjoin(Usuario, Usuario.id == MovimentoFiado.usuario_id)
        .where(MovimentoFiado.loja_id == ator.loja_id, MovimentoFiado.cliente_id == cliente_id)
        .order_by(MovimentoFiado.criado_em.desc())
        .limit(200)
    )
    return [
        {
            "id": str(m.id),
            "tipo": m.tipo,
            "valor": str(m.valor),
            "saldo_apos": str(m.saldo_apos),
            "metodo": NOME_METODO.get(m.metodo, m.metodo) if m.metodo else None,
            "motivo": m.motivo,
            "por": nome,
            "criado_em": m.criado_em.isoformat(),
        }
        for m, nome in linhas
    ]
