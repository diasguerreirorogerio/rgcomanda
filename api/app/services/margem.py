"""Custo e margem por produto (CMV pela ficha técnica).

O custo de um produto é a soma, na ficha técnica, de quantidade × último custo
de cada insumo. Sem ficha, ou com insumo sem custo, o custo fica "incompleto"
e o produto aparece marcado. O CMV do período usa o custo de hoje sobre o que
foi vendido (o sistema não guarda o custo do dia da venda), somando o custo das
opções de adicional escolhidas.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, column, func, select, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Categoria, FichaTecnica, Insumo, Pedido, PedidoItem, Produto, Sessao
from app.schemas.comum import arredondar
from app.services.relatorios import Periodo, _item_vendido, _vendas_base

ZERO = Decimal("0.00")


@dataclass
class Custo:
    valor: Decimal = Decimal("0")
    completo: bool = True
    tem_ficha: bool = False


async def custos(
    db: AsyncSession, loja_id: uuid.UUID
) -> tuple[dict[uuid.UUID, Custo], dict[uuid.UUID, Custo]]:
    """Custo unitário de cada produto e de cada opção de adicional com ficha."""
    por_produto: dict[uuid.UUID, Custo] = defaultdict(Custo)
    por_opcao: dict[uuid.UUID, Custo] = defaultdict(Custo)
    linhas = await db.execute(
        select(FichaTecnica, Insumo)
        .join(
            Insumo,
            and_(Insumo.loja_id == FichaTecnica.loja_id, Insumo.id == FichaTecnica.insumo_id),
        )
        .where(FichaTecnica.loja_id == loja_id)
    )
    for ficha, insumo in linhas:
        alvo = (
            por_produto[ficha.produto_id] if ficha.produto_id else por_opcao[ficha.opcao_id]  # type: ignore[index]
        )
        alvo.tem_ficha = True
        if insumo.ultimo_custo is None:
            alvo.completo = False
            continue
        alvo.valor += ficha.quantidade * insumo.ultimo_custo
    return dict(por_produto), dict(por_opcao)


def _pct(parte: Decimal, total: Decimal) -> str | None:
    if total <= 0:
        return None
    return str((parte * 100 / total).quantize(Decimal("0.1")))


async def relatorio(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> dict[str, Any]:
    """Tabela do cardápio (preço, custo, margem) e o CMV do período."""
    por_produto, por_opcao = await custos(db, loja_id)

    vendas = {
        pid: (Decimal(q or 0), Decimal(t or 0))
        for pid, q, t in await db.execute(
            select(
                PedidoItem.produto_id,
                func.sum(PedidoItem.quantidade),
                func.sum(PedidoItem.total),
            )
            .join(Pedido, _item_vendido())
            .where(*_vendas_base(loja_id, p), PedidoItem.produto_id.is_not(None))
            .group_by(PedidoItem.produto_id)
        )
    }
    # Custo dos adicionais vendidos: cada opção escolhida × quantidade do item.
    elem = func.jsonb_array_elements(PedidoItem.adicionais_snapshot).table_valued(
        column("value", JSONB)
    )
    custo_adicionais: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0"))
    for pid, opcao, qtd in await db.execute(
        select(PedidoItem.produto_id, elem.c.value["opcao_id"].astext, PedidoItem.quantidade)
        .select_from(PedidoItem)
        .join(Pedido, _item_vendido())
        .join(elem, true())
        .where(*_vendas_base(loja_id, p), PedidoItem.produto_id.is_not(None))
    ):
        try:
            c = por_opcao.get(uuid.UUID(opcao))
        except (TypeError, ValueError):
            c = None
        if c is not None:
            custo_adicionais[pid] += c.valor * Decimal(qtd or 0)

    produtos = await db.execute(
        select(Produto, Categoria)
        .join(
            Categoria,
            and_(Categoria.loja_id == Produto.loja_id, Categoria.id == Produto.categoria_id),
        )
        .where(Produto.loja_id == loja_id)
        .order_by(Categoria.ordem, Categoria.nome, Produto.nome)
    )
    itens = []
    receita_total, cmv_total = ZERO, ZERO
    sem_custo = 0
    for prod, cat in produtos:
        c = por_produto.get(prod.id, Custo())
        custo = arredondar(c.valor)
        conhecido = c.tem_ficha and c.completo
        if not conhecido:
            sem_custo += 1
        qtd, receita = vendas.get(prod.id, (Decimal("0"), Decimal("0")))
        cmv = arredondar(c.valor * qtd + custo_adicionais.get(prod.id, Decimal("0")))
        receita_total += receita
        cmv_total += cmv
        margem = prod.preco - custo
        itens.append(
            {
                "produto_id": str(prod.id),
                "produto": prod.nome,
                "categoria": cat.nome,
                "unidade": prod.unidade,
                "preco": str(prod.preco),
                "custo": str(custo) if c.tem_ficha else None,
                "custo_completo": conhecido,
                "margem": str(arredondar(margem)) if conhecido else None,
                "margem_pct": _pct(margem, prod.preco) if conhecido else None,
                "cmv_pct": _pct(custo, prod.preco) if conhecido else None,
                "vendidos": format(qtd.normalize(), "f"),
                "receita": str(arredondar(receita)),
                "cmv": str(cmv),
                "lucro_bruto": str(arredondar(receita - cmv)),
            }
        )
    # Rodízio: os itens saem a R$ 0 e a receita vem do preço por pessoa.
    rodizio = Decimal(
        await db.scalar(
            select(func.coalesce(func.sum(Sessao.rodizio_valor), 0)).where(
                Sessao.loja_id == loja_id,
                Sessao.status == "fechada",
                Sessao.fechada_em >= p.inicio,
                Sessao.fechada_em < p.fim,
            )
        )
        or 0
    )
    receita_total += rodizio
    return {
        "de": p.de.isoformat(),
        "ate": p.ate.isoformat(),
        "itens": itens,
        "totais": {
            "receita": str(arredondar(receita_total)),
            "receita_rodizio": str(arredondar(rodizio)),
            "cmv": str(arredondar(cmv_total)),
            "cmv_pct": _pct(cmv_total, receita_total),
            "lucro_bruto": str(arredondar(receita_total - cmv_total)),
            "produtos_sem_custo": sem_custo,
        },
    }
