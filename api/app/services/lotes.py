"""Validade e lotes no estoque.

Uma entrada de insumo com data de validade cria um lote com aquela
quantidade. O que sai do estoque (baixa dos pedidos, perda, contagem menor)
desconta primeiro dos lotes que vencem antes (o primeiro que vence é o
primeiro que sai). Estorno de pedido cancelado volta para o saldo do insumo,
mas não para um lote (não dá para saber de qual lote ele saiu).

A loja vê os lotes vencidos e os que vencem nos próximos dias
(`loja.config["estoque"]["aviso_validade_dias"]`, padrão 3), recebe o aviso no
painel e, com o Telegram ligado, uma mensagem por dia. "Descartar" um lote
vencido lança a perda do que sobrou dele.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Insumo, Loja, LoteInsumo

ZERO = Decimal("0")
AVISO_PADRAO_DIAS = 3


def aviso_dias(loja: Loja) -> int:
    cfg = (loja.config or {}).get("estoque") or {}
    return int(cfg.get("aviso_validade_dias", AVISO_PADRAO_DIAS))


def hoje(loja: Loja) -> date:
    return datetime.now(UTC).astimezone(ZoneInfo(loja.fuso)).date()


def _q(v: Decimal) -> str:
    t = f"{v.quantize(Decimal('0.001')):f}"
    return t.rstrip("0").rstrip(".") if "." in t else t


def saida(lote: LoteInsumo, insumo: Insumo | None, dia: date) -> dict[str, Any]:
    dias = (lote.validade - dia).days
    return {
        "id": str(lote.id),
        "insumo_id": str(lote.insumo_id),
        "insumo": insumo.nome if insumo else None,
        "unidade": insumo.unidade if insumo else None,
        "codigo": lote.codigo,
        "validade": lote.validade.isoformat(),
        "dias_para_vencer": dias,
        "vencido": dias < 0,
        "quantidade": _q(lote.quantidade),
        "saldo": _q(lote.saldo),
        "descartado_em": lote.descartado_em.isoformat() if lote.descartado_em else None,
    }


def criar(
    db: AsyncSession,
    insumo: Insumo,
    *,
    quantidade: Decimal,
    validade: date,
    codigo: str | None,
    usuario_id: uuid.UUID | None,
) -> LoteInsumo:
    if quantidade <= 0:
        raise ErroApi("quantidade_invalida", "Informe a quantidade do lote.", 422)
    lote = LoteInsumo(
        loja_id=insumo.loja_id,
        insumo_id=insumo.id,
        codigo=(codigo or "").strip()[:30] or None,
        validade=validade,
        quantidade=quantidade,
        saldo=quantidade,
        criado_por=usuario_id,
    )
    db.add(lote)
    return lote


async def consumir(
    db: AsyncSession, insumo_id: uuid.UUID, loja_id: uuid.UUID, qtd: Decimal
) -> None:
    """Desconta `qtd` dos lotes com saldo, do que vence primeiro ao último.
    O que passar da soma dos lotes sai do saldo sem lote (entradas antigas)."""
    if qtd <= 0:
        return
    lotes = list(
        await db.scalars(
            select(LoteInsumo)
            .where(
                LoteInsumo.loja_id == loja_id,
                LoteInsumo.insumo_id == insumo_id,
                LoteInsumo.saldo > 0,
            )
            .order_by(LoteInsumo.validade, LoteInsumo.criado_em)
            .with_for_update()
        )
    )
    resta = qtd
    for lote in lotes:
        if resta <= 0:
            break
        tira = min(lote.saldo, resta)
        lote.saldo = lote.saldo - tira
        resta -= tira


async def ajustar_ao_saldo(db: AsyncSession, insumo: Insumo) -> None:
    """Depois de uma contagem: a soma dos lotes não pode passar do saldo do insumo."""
    lotes = list(
        await db.scalars(
            select(LoteInsumo).where(
                LoteInsumo.loja_id == insumo.loja_id,
                LoteInsumo.insumo_id == insumo.id,
                LoteInsumo.saldo > 0,
            )
        )
    )
    soma = sum((lote.saldo for lote in lotes), ZERO)
    excesso = soma - max(insumo.saldo, ZERO)
    if excesso > 0:
        await consumir(db, insumo.id, insumo.loja_id, excesso)


async def vencendo(
    db: AsyncSession, loja: Loja, dias: int | None = None
) -> list[tuple[LoteInsumo, Insumo]]:
    """Lotes com saldo vencidos ou que vencem em até `dias` dias."""
    dias = aviso_dias(loja) if dias is None else dias
    limite = hoje(loja) + timedelta(days=dias)
    linhas = await db.execute(
        select(LoteInsumo, Insumo)
        .join(Insumo, (Insumo.loja_id == LoteInsumo.loja_id) & (Insumo.id == LoteInsumo.insumo_id))
        .where(
            LoteInsumo.loja_id == loja.id,
            LoteInsumo.saldo > 0,
            LoteInsumo.validade <= limite,
            Insumo.ativo.is_(True),
        )
        .order_by(LoteInsumo.validade, Insumo.nome)
    )
    return [(lote, ins) for lote, ins in linhas.all()]


async def do_insumo(db: AsyncSession, loja_id: uuid.UUID, insumo_id: uuid.UUID) -> list[LoteInsumo]:
    return list(
        await db.scalars(
            select(LoteInsumo)
            .where(LoteInsumo.loja_id == loja_id, LoteInsumo.insumo_id == insumo_id)
            .order_by(LoteInsumo.saldo == 0, LoteInsumo.validade)
            .limit(100)
        )
    )


def texto_aviso(loja: Loja, linhas: list[tuple[LoteInsumo, Insumo]]) -> str | None:
    if not linhas:
        return None
    dia = hoje(loja)
    partes = []
    for lote, ins in linhas[:15]:
        d = (lote.validade - dia).days
        quando = (
            f"venceu há {-d} dia(s)"
            if d < 0
            else "vence hoje"
            if d == 0
            else f"vence em {d} dia(s)"
        )
        codigo = f" (lote {lote.codigo})" if lote.codigo else ""
        partes.append(f"• {ins.nome}{codigo}: {_q(lote.saldo)} {ins.unidade}, {quando}")
    extra = f"\n… e mais {len(linhas) - 15}." if len(linhas) > 15 else ""
    return "Validade no estoque:\n" + "\n".join(partes) + extra
