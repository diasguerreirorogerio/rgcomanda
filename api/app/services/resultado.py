"""Resultado do período: o que entrou menos o que custou (estimativa gerencial).

- Receita: total das contas fechadas (com taxas, já sem descontos).
- Taxas de recebimento: pagamentos do período × taxa da tela de conferência.
- CMV: ficha técnica pelo custo de hoje (o mesmo da tela de margem).
- Equipe e entregas: taxa de serviço, comissão e taxa dos entregadores.
- Despesas: contas a pagar com vencimento no período, pagas ou não. Nota de
  compra de insumos fica fora, porque esse gasto já aparece no CMV.
"""

from decimal import Decimal
from typing import Any

from sqlalchemy import and_, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ContaPagar, Loja, MovimentoEstoque, Pagamento, Sessao
from app.schemas.comum import arredondar
from app.services import conferencia, margem, relatorios
from app.services.relatorios import Periodo

ZERO = Decimal("0.00")


async def relatorio(db: AsyncSession, loja: Loja, p: Periodo) -> dict[str, Any]:
    receita, servico = (
        await db.execute(
            select(
                func.coalesce(func.sum(Sessao.total), 0),
                func.coalesce(func.sum(Sessao.taxa_servico), 0),
            ).where(
                Sessao.loja_id == loja.id,
                Sessao.status == "fechada",
                Sessao.fechada_em >= p.inicio,
                Sessao.fechada_em < p.fim,
            )
        )
    ).one()

    cfg = conferencia.taxas(loja)
    quando = func.coalesce(Pagamento.pago_em, Pagamento.criado_em)
    taxas = ZERO
    for metodo, soma in await db.execute(
        select(Pagamento.metodo, func.sum(Pagamento.valor))
        .where(
            Pagamento.loja_id == loja.id,
            Pagamento.status == "pago",
            Pagamento.metodo.in_(list(cfg)),
            quando >= p.inicio,
            quando < p.fim,
        )
        .group_by(Pagamento.metodo)
    ):
        taxas += soma * Decimal(str(cfg[metodo]["taxa_pct"])) / 100

    m = await margem.relatorio(db, loja.id, p)
    cmv = Decimal(m["totais"]["cmv"])
    sem_custo = sum(1 for i in m["itens"] if not i["custo_completo"] and Decimal(i["vendidos"]) > 0)
    comissoes = sum(
        (Decimal(c["comissao"]) for c in await relatorios.comissoes(db, loja.id, p)), ZERO
    )
    entregas = sum(
        (Decimal(e["taxas"]) for e in await relatorios.entregadores(db, loja.id, p)), ZERO
    )

    de_estoque = exists().where(
        and_(
            MovimentoEstoque.loja_id == ContaPagar.loja_id,
            MovimentoEstoque.conta_pagar_id == ContaPagar.id,
        )
    )
    contas = list(
        await db.scalars(
            select(ContaPagar)
            .where(
                ContaPagar.loja_id == loja.id,
                ContaPagar.status != "cancelada",
                ContaPagar.vencimento >= p.de,
                ContaPagar.vencimento <= p.ate,
                ~de_estoque,
            )
            .order_by(ContaPagar.valor.desc())
        )
    )
    despesas = sum((c.valor for c in contas), ZERO)

    linhas = [
        ("receita", "Contas fechadas", Decimal(receita)),
        ("taxas", "Taxas de cartão e apps", -taxas),
        ("cmv", "Custo dos produtos vendidos (CMV)", -cmv),
        ("servico", "Taxa de serviço dos garçons", -Decimal(servico)),
        ("comissoes", "Comissões", -comissoes),
        ("entregas", "Taxa dos entregadores", -entregas),
        ("despesas", "Contas a pagar do período", -despesas),
    ]
    valores = [(c, n, arredondar(v)) for c, n, v in linhas]
    total = sum((v for _, _, v in valores), ZERO)
    return {
        "de": p.de.isoformat(),
        "ate": p.ate.isoformat(),
        # `+ ZERO` evita "-0.00".
        "linhas": [{"codigo": c, "nome": n, "valor": str(v + ZERO)} for c, n, v in valores],
        "resultado": str(total + ZERO),
        "resultado_pct": margem._pct(total, Decimal(receita)),
        "produtos_sem_custo": sem_custo,
        "despesas": [
            {
                "descricao": c.descricao,
                "vencimento": c.vencimento.isoformat(),
                "valor": str(c.valor),
                "status": c.status,
            }
            for c in contas[:20]
        ],
    }
