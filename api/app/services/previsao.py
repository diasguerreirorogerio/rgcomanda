"""Previsão de vendas: quanto produzir num dia, pelo histórico do mesmo dia da
semana.

Olha as últimas N semanas no mesmo dia da semana (ex.: as últimas 8 sextas),
conta só os dias em que a loja vendeu (feriado fechado não puxa a média para
baixo) e sugere a média por produto mais uma margem de segurança. Com a
ficha técnica, soma também os insumos que essa produção consome.
"""

import math
import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Categoria, FichaTecnica, Insumo, Loja, Pedido, PedidoItem, Produto
from app.services.relatorios import Periodo, _item_vendido, _local

DIAS = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")


def _fmt(v: Decimal) -> str:
    return format(v.normalize(), "f")


def _sugerido(media: Decimal, margem_pct: int, unidade: str) -> Decimal:
    alvo = media * (100 + margem_pct) / 100
    if alvo <= 0:
        return Decimal("0")
    if unidade == "kg":
        return alvo.quantize(Decimal("0.1"), rounding=ROUND_CEILING)
    return Decimal(math.ceil(alvo))


async def prever(
    db: AsyncSession, loja: Loja, dia: date, *, semanas: int, margem_pct: int
) -> dict[str, Any]:
    datas = [dia - timedelta(weeks=k) for k in range(1, semanas + 1)]
    p = Periodo(min(datas), max(datas), loja.fuso)
    dia_local = func.date(_local(Pedido.criado_em, loja.fuso))
    base = [
        Pedido.loja_id == loja.id,
        Pedido.status != "cancelado",
        Pedido.criado_em >= p.inicio,
        Pedido.criado_em < p.fim,
        dia_local.in_(datas),
    ]
    abertos = sorted(
        d for d in await db.scalars(select(dia_local).where(*base).group_by(dia_local))
    )
    vendas: dict[uuid.UUID, dict[date, Decimal]] = defaultdict(dict)
    for pid, d, qtd in await db.execute(
        select(PedidoItem.produto_id, dia_local, func.sum(PedidoItem.quantidade))
        .join(Pedido, _item_vendido())
        .where(*base, PedidoItem.produto_id.is_not(None))
        .group_by(PedidoItem.produto_id, dia_local)
    ):
        vendas[pid][d] = Decimal(qtd)
    resposta: dict[str, Any] = {
        "data": dia.isoformat(),
        "dia_semana": DIAS[dia.weekday()],
        "semanas": semanas,
        "margem_pct": margem_pct,
        "dias_considerados": [d.isoformat() for d in abertos],
        "itens": [],
        "insumos": [],
    }
    if not abertos or not vendas:
        return resposta

    produtos = {
        prod.id: (prod, cat)
        for prod, cat in await db.execute(
            select(Produto, Categoria)
            .join(
                Categoria,
                and_(Categoria.loja_id == Produto.loja_id, Categoria.id == Produto.categoria_id),
            )
            .where(Produto.loja_id == loja.id, Produto.id.in_(list(vendas)))
        )
    }
    n = Decimal(len(abertos))
    sugestoes: dict[uuid.UUID, Decimal] = {}
    itens = []
    for pid, por_dia in vendas.items():
        if pid not in produtos:
            continue
        prod, cat = produtos[pid]
        total = sum(por_dia.values(), Decimal("0"))
        media = total / n
        sugerido = _sugerido(media, margem_pct, prod.unidade)
        sugestoes[pid] = sugerido
        ultimo = por_dia.get(abertos[-1], Decimal("0"))
        itens.append(
            {
                "produto_id": str(pid),
                "produto": prod.nome,
                "categoria": cat.nome,
                "unidade": prod.unidade,
                "setor_preparo": prod.setor_preparo,
                "media": _fmt(media.quantize(Decimal("0.01"))),
                "minimo": _fmt(min(por_dia.get(d, Decimal("0")) for d in abertos)),
                "maximo": _fmt(max(por_dia.values())),
                "ultimo": _fmt(ultimo),
                "sugerido": _fmt(sugerido),
            }
        )
    itens.sort(key=lambda i: (-Decimal(i["sugerido"]), i["produto"]))
    resposta["itens"] = itens

    insumos: dict[uuid.UUID, tuple[Insumo, Decimal]] = {}
    for ficha, ins in await db.execute(
        select(FichaTecnica, Insumo)
        .join(
            Insumo,
            and_(Insumo.loja_id == FichaTecnica.loja_id, Insumo.id == FichaTecnica.insumo_id),
        )
        .where(FichaTecnica.loja_id == loja.id, FichaTecnica.produto_id.in_(list(sugestoes)))
    ):
        qtd = ficha.quantidade * sugestoes[ficha.produto_id]  # type: ignore[index]
        atual = insumos.get(ins.id, (ins, Decimal("0")))[1]
        insumos[ins.id] = (ins, atual + qtd)
    resposta["insumos"] = sorted(
        (
            {
                "insumo_id": str(ins.id),
                "insumo": ins.nome,
                "unidade": ins.unidade,
                "necessario": _fmt(qtd.quantize(Decimal("0.001"))),
                "saldo": _fmt(ins.saldo),
                "falta": _fmt(max(Decimal("0"), qtd - ins.saldo).quantize(Decimal("0.001"))),
            }
            for ins, qtd in insumos.values()
        ),
        key=lambda i: i["insumo"],
    )
    return resposta
