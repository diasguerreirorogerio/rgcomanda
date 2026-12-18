"""Combos: um produto do cardápio que junta outros, com preço próprio.

O combo é um produto comum (categoria, preço, adicionais, foto). A lista do
que vem nele fica em `combo_item`. No pedido, o item guarda a lista
(`componentes`) para a cozinha ver e o estoque baixa a ficha de cada parte.
Combo dentro de combo não pode. Se uma parte acaba, o combo fica esgotado.
"""

import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import ComboItem, Produto


async def componentes(
    db: AsyncSession, loja_id: uuid.UUID, combo_ids: set[uuid.UUID] | None = None
) -> dict[uuid.UUID, list[tuple[Produto, Decimal]]]:
    """combo_id → [(produto, quantidade)] na ordem definida."""
    stmt = (
        select(ComboItem, Produto)
        .join(
            Produto, (Produto.id == ComboItem.produto_id) & (Produto.loja_id == ComboItem.loja_id)
        )
        .where(ComboItem.loja_id == loja_id)
        .order_by(ComboItem.ordem, Produto.nome)
    )
    if combo_ids is not None:
        if not combo_ids:
            return {}
        stmt = stmt.where(ComboItem.combo_id.in_(combo_ids))
    saida: dict[uuid.UUID, list[tuple[Produto, Decimal]]] = defaultdict(list)
    for ci, p in (await db.execute(stmt)).all():
        saida[ci.combo_id].append((p, ci.quantidade))
    return dict(saida)


def snapshot(partes: list[tuple[Produto, Decimal]]) -> list[dict[str, Any]]:
    return [
        {"produto_id": str(p.id), "nome": p.nome, "quantidade": str(q.normalize())}
        for p, q in partes
    ]


async def definir(
    db: AsyncSession,
    loja_id: uuid.UUID,
    combo: Produto,
    itens: list[tuple[uuid.UUID, Decimal]],
) -> list[tuple[Produto, Decimal]]:
    """Troca a lista do combo. Lista vazia: o produto deixa de ser combo."""
    ids = [pid for pid, _ in itens]
    if len(set(ids)) != len(ids):
        raise ErroApi("combo_invalido", "Produto repetido no combo.", 422)
    if combo.id in ids:
        raise ErroApi("combo_invalido", "O combo não pode conter ele mesmo.", 422)
    produtos = {
        p.id: p
        for p in await db.scalars(
            select(Produto).where(Produto.loja_id == loja_id, Produto.id.in_(ids))
        )
    }
    if len(produtos) != len(ids):
        raise ErroApi("produto_invalido", "Algum produto não existe nesta loja.", 422)
    if ids:
        aninhado = await db.scalar(
            select(ComboItem.combo_id).where(
                ComboItem.loja_id == loja_id, ComboItem.combo_id.in_(ids)
            )
        )
        if aninhado is not None:
            raise ErroApi("combo_invalido", "Um combo não pode ter outro combo dentro.", 422)
        e_parte = await db.scalar(
            select(ComboItem.id).where(
                ComboItem.loja_id == loja_id, ComboItem.produto_id == combo.id
            )
        )
        if e_parte is not None:
            raise ErroApi(
                "combo_invalido",
                "Este produto já faz parte de outro combo e não pode virar combo.",
                422,
            )
    await db.execute(
        delete(ComboItem).where(ComboItem.loja_id == loja_id, ComboItem.combo_id == combo.id)
    )
    for ordem, (pid, qtd) in enumerate(itens):
        db.add(
            ComboItem(
                loja_id=loja_id, combo_id=combo.id, produto_id=pid, quantidade=qtd, ordem=ordem
            )
        )
    await db.flush()
    return [(produtos[pid], qtd) for pid, qtd in itens]
