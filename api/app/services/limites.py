"""Quantidade limitada por dia (ex.: 30 feijoadas).

O vendido hoje sai dos próprios pedidos do dia (no fuso da loja), então item ou
pedido cancelado devolve a vaga sozinho. A parte de um combo também conta.
"""

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Loja, Pedido, PedidoItem

ZERO = Decimal("0")


def texto(q: Decimal) -> str:
    return format(q.normalize(), "f")


async def vendidos(
    db: AsyncSession, loja_id: uuid.UUID, dia: date, ids: set[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    total: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    if not ids:
        return total
    ligacao = and_(Pedido.loja_id == PedidoItem.loja_id, Pedido.id == PedidoItem.pedido_id)
    base = (
        PedidoItem.loja_id == loja_id,
        PedidoItem.status == "normal",
        Pedido.data_ref == dia,
        Pedido.status != "cancelado",
    )
    for pid, qtd in await db.execute(
        select(PedidoItem.produto_id, func.sum(PedidoItem.quantidade))
        .join(Pedido, ligacao)
        .where(*base, PedidoItem.produto_id.in_(ids))
        .group_by(PedidoItem.produto_id)
    ):
        total[pid] += qtd
    for partes, qtd in await db.execute(
        select(PedidoItem.componentes, PedidoItem.quantidade)
        .join(Pedido, ligacao)
        .where(*base, func.jsonb_array_length(PedidoItem.componentes) > 0)
    ):
        for c in partes:
            pid = uuid.UUID(c["produto_id"])
            if pid in ids:
                total[pid] += qtd * Decimal(c["quantidade"])
    return total


async def aplicar_no_cardapio(
    db: AsyncSession, loja: Loja, estrutura: dict[str, Any]
) -> dict[str, Any]:
    """Acrescenta `restam` aos produtos com limite; no zero, ficam esgotados."""
    limitados = [p for c in estrutura["categorias"] for p in c["produtos"] if p.get("limite_dia")]
    if not limitados:
        return estrutura
    dia = datetime.now(UTC).astimezone(ZoneInfo(loja.fuso)).date()
    feitos = await vendidos(db, loja.id, dia, {uuid.UUID(p["id"]) for p in limitados})
    for p in limitados:
        restam = max(ZERO, Decimal(p["limite_dia"]) - feitos[uuid.UUID(p["id"])])
        p["restam"] = texto(restam)
        if restam <= 0:
            p["disponivel"] = False
    return estrutura
