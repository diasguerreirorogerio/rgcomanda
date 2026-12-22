"""Admin: programa de fidelidade com cashback (dono, gerente)."""

import uuid
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import ClienteFidelidade, Loja, MovimentoFidelidade
from app.perfis import AREAS
from app.schemas.comum import Dinheiro
from app.services import aniversario, fidelidade
from app.services.eventos import registrar
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin/fidelidade", tags=["admin: fidelidade"])
admin = exigir_perfil(*AREAS["admin"])


class ConfigFidelidade(BaseModel):
    ativo: bool
    pct: Dinheiro = Field(ge=Decimal("0.1"), le=Decimal("30"))
    validade_dias: int = Field(ge=0, le=730)
    resgate_minimo: Dinheiro = Field(ge=Decimal("0"), le=Decimal("1000"))
    # Indique um amigo: bônus em cashback para quem indicou, no primeiro pedido
    # do indicado (0 = desligado).
    indicacao_bonus: Dinheiro = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("500"))


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.scalar(select(Loja).where(Loja.id == ator.loja_id).with_for_update())
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


def _saida(loja: Loja) -> dict[str, Any]:
    return ConfigFidelidade.model_validate(fidelidade.config_fidelidade(loja)).model_dump(
        mode="json"
    )


@router.get("")
async def ver_config(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _saida(await _loja(db, ator))


@router.put("")
async def salvar_config(
    entrada: ConfigFidelidade, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    loja.config = {**(loja.config or {}), "fidelidade": entrada.model_dump(mode="json")}
    await db.commit()
    await db.refresh(loja)
    return _saida(loja)


def _cliente_saida(c: ClienteFidelidade) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "telefone": c.telefone,
        "nome": c.nome,
        "saldo": str(c.saldo),
        "consentido_em": c.consentido_em.isoformat(),
        "ultimo_credito_em": c.ultimo_credito_em.isoformat() if c.ultimo_credito_em else None,
        "nascimento": c.nascimento.isoformat() if c.nascimento else None,
        "codigo_indicacao": c.codigo_indicacao,
        "indicado": c.indicado_por_id is not None,
        "indicacao_creditada_em": c.indicacao_creditada_em.isoformat()
        if c.indicacao_creditada_em
        else None,
    }


@router.get("/clientes")
async def listar_clientes(
    busca: str = Query(default="", max_length=60),
    limite: int = Query(default=100, ge=1, le=500),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> list[dict[str, Any]]:
    q = select(ClienteFidelidade).where(ClienteFidelidade.loja_id == ator.loja_id)
    termo = busca.strip()
    if termo:
        digitos = "".join(ch for ch in termo if ch.isdigit())
        filtros = [ClienteFidelidade.nome.ilike(f"%{termo}%")]
        if digitos:
            filtros.append(ClienteFidelidade.telefone.contains(digitos))
        q = q.where(or_(*filtros))
    q = q.order_by(ClienteFidelidade.saldo.desc(), ClienteFidelidade.criado_em.desc()).limit(limite)
    return [_cliente_saida(c) for c in await db.scalars(q)]


class ClienteEdicao(BaseModel):
    nome: str | None = Field(default=None, max_length=60)
    nascimento: date | None = None

    @field_validator("nascimento")
    @classmethod
    def _nascimento(cls, v: date | None) -> date | None:
        if v is not None and not (date(1900, 1, 1) <= v <= date.today()):
            raise ValueError("Data de nascimento inválida.")
        return v


@router.put("/clientes/{cliente_id}")
async def editar_cliente(
    cliente_id: uuid.UUID,
    entrada: ClienteEdicao,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Corrige nome e data de nascimento (o celular é a identidade do cliente)."""
    c = await db.scalar(
        select(ClienteFidelidade).where(
            ClienteFidelidade.loja_id == ator.loja_id, ClienteFidelidade.id == cliente_id
        )
    )
    if c is None:
        raise ErroApi("nao_encontrado", "Cliente não encontrado.", 404)
    c.nome = " ".join((entrada.nome or "").split()) or None
    c.nascimento = entrada.nascimento
    await db.commit()
    return _cliente_saida(c)


# --- Cupom de aniversário -------------------------------------------------------------


class ConfigAniversario(BaseModel):
    ativo: bool
    tipo: Literal["percentual", "valor"]
    valor: Dinheiro = Field(gt=Decimal("0"), le=Decimal("1000"))
    pedido_minimo: Dinheiro = Field(ge=Decimal("0"), le=Decimal("10000"))
    texto: str = Field(min_length=10, max_length=500)

    @model_validator(mode="after")
    def _pct(self) -> "ConfigAniversario":
        if self.tipo == "percentual" and self.valor > 100:
            raise ValueError("O desconto em % vai até 100.")
        return self


def _saida_aniversario(loja: Loja) -> dict[str, Any]:
    return ConfigAniversario.model_validate(aniversario.config_aniversario(loja)).model_dump(
        mode="json"
    )


@router.get("/aniversario")
async def ver_aniversario(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _saida_aniversario(await _loja(db, ator))


@router.put("/aniversario")
async def salvar_aniversario(
    entrada: ConfigAniversario,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    loja.config = {**(loja.config or {}), "aniversario": entrada.model_dump(mode="json")}
    criados = await aniversario.gerar(db, loja)  # quem faz aniversário este mês já ganha
    await db.commit()
    await db.refresh(loja)
    return {**_saida_aniversario(loja), "cupons_gerados": criados}


@router.get("/clientes/{cliente_id}/movimentos")
async def movimentos(
    cliente_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    return [
        {
            "id": str(m.id),
            "tipo": m.tipo,
            "valor": str(m.valor),
            "saldo_apos": str(m.saldo_apos),
            "sessao_id": str(m.sessao_id) if m.sessao_id else None,
            "criado_em": m.criado_em.isoformat(),
        }
        for m in await db.scalars(
            select(MovimentoFidelidade)
            .where(
                MovimentoFidelidade.loja_id == ator.loja_id,
                MovimentoFidelidade.cliente_id == cliente_id,
            )
            .order_by(MovimentoFidelidade.criado_em.desc())
            .limit(200)
        )
    ]


@router.delete("/clientes/{cliente_id}", status_code=204)
async def excluir_cliente(
    cliente_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    """LGPD: apaga o cadastro (celular, nome, saldo e histórico) a pedido do cliente."""
    c = await db.scalar(
        select(ClienteFidelidade).where(
            ClienteFidelidade.loja_id == ator.loja_id, ClienteFidelidade.id == cliente_id
        )
    )
    if c is None:
        raise ErroApi("nao_encontrado", "Cliente não encontrado.", 404)
    saldo = c.saldo
    await fidelidade.sessoes_sem_cliente(db, c.id)
    await db.delete(c)
    registrar(
        db,
        ator.loja_id,
        "fidelidade.cliente_excluido",
        ref_tabela="cliente_fidelidade",
        ref_id=cliente_id,
        usuario_id=ator.usuario_id,
        dados={"saldo": str(saldo)},
    )
    await db.commit()
    return Response(status_code=204)
