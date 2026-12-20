"""Fornecedores, contas a pagar, entrada de compras e sugestão de compra.

Uma compra registra a entrada de vários insumos de uma vez (com o custo de
cada um) e gera uma conta a pagar ligada a essas entradas. A sugestão de
compra olha o consumo das últimas semanas (baixas pelas vendas e perdas) e
calcula quanto repor para durar os próximos dias sem cair abaixo do mínimo.
"""

import math
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import ContaPagar, Fornecedor, Insumo, Loja, MovimentoEstoque
from app.services import estoque
from app.services.eventos import registrar

ZERO = Decimal("0.00")


def numero(v: Decimal) -> str:
    """Número sem zeros à direita e sem notação científica (10, não 1E+1)."""
    return format(v.normalize(), "f")


def hoje(loja: Loja) -> date:
    return datetime.now(ZoneInfo(loja.fuso)).date()


def saida_fornecedor(f: Fornecedor) -> dict[str, Any]:
    return {
        "id": str(f.id),
        "nome": f.nome,
        "documento": f.documento,
        "telefone": f.telefone,
        "email": f.email,
        "observacao": f.observacao,
        "ativo": f.ativo,
    }


def saida_conta(c: ContaPagar, fornecedor: Fornecedor | None, dia: date) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "descricao": c.descricao,
        "documento": c.documento,
        "valor": str(c.valor),
        "vencimento": c.vencimento.isoformat(),
        "status": c.status,
        "vencida": c.status == "aberta" and c.vencimento < dia,
        "pago_em": c.pago_em.isoformat() if c.pago_em else None,
        "forma_pagamento": c.forma_pagamento,
        "observacao": c.observacao,
        "fornecedor": {"id": str(fornecedor.id), "nome": fornecedor.nome} if fornecedor else None,
        "criado_em": c.criado_em.isoformat() if c.criado_em else None,
    }


async def obter_fornecedor(
    db: AsyncSession, loja_id: uuid.UUID, fornecedor_id: uuid.UUID
) -> Fornecedor:
    f = await db.scalar(
        select(Fornecedor).where(Fornecedor.loja_id == loja_id, Fornecedor.id == fornecedor_id)
    )
    if f is None:
        raise ErroApi("fornecedor_nao_encontrado", "Fornecedor não encontrado.", 404)
    return f


async def obter_conta(db: AsyncSession, loja_id: uuid.UUID, conta_id: uuid.UUID) -> ContaPagar:
    c = await db.scalar(
        select(ContaPagar)
        .where(ContaPagar.loja_id == loja_id, ContaPagar.id == conta_id)
        .with_for_update()
    )
    if c is None:
        raise ErroApi("nao_encontrado", "Conta a pagar não encontrada.", 404)
    return c


async def listar_contas(
    db: AsyncSession,
    loja: Loja,
    *,
    status: str | None,
    fornecedor_id: uuid.UUID | None,
    de: date | None,
    ate: date | None,
) -> dict[str, Any]:
    dia = hoje(loja)
    q = (
        select(ContaPagar, Fornecedor)
        .outerjoin(
            Fornecedor,
            and_(
                Fornecedor.loja_id == ContaPagar.loja_id,
                Fornecedor.id == ContaPagar.fornecedor_id,
            ),
        )
        .where(ContaPagar.loja_id == loja.id)
    )
    if status == "vencidas":
        q = q.where(ContaPagar.status == "aberta", ContaPagar.vencimento < dia)
    elif status:
        q = q.where(ContaPagar.status == status)
    if fornecedor_id:
        q = q.where(ContaPagar.fornecedor_id == fornecedor_id)
    if de:
        q = q.where(ContaPagar.vencimento >= de)
    if ate:
        q = q.where(ContaPagar.vencimento <= ate)
    q = q.order_by(ContaPagar.vencimento, ContaPagar.criado_em).limit(500)
    contas = [saida_conta(c, f, dia) for c, f in await db.execute(q)]

    abertas = (
        await db.execute(
            select(
                func.coalesce(func.sum(ContaPagar.valor), ZERO),
                func.coalesce(func.sum(ContaPagar.valor).filter(ContaPagar.vencimento < dia), ZERO),
                func.coalesce(
                    func.sum(ContaPagar.valor).filter(
                        ContaPagar.vencimento >= dia,
                        ContaPagar.vencimento <= dia + timedelta(days=7),
                    ),
                    ZERO,
                ),
            ).where(ContaPagar.loja_id == loja.id, ContaPagar.status == "aberta")
        )
    ).one()
    return {
        "contas": contas,
        "totais": {
            "em_aberto": str(abertas[0]),
            "vencido": str(abertas[1]),
            "proximos_7_dias": str(abertas[2]),
        },
    }


async def registrar_compra(
    db: AsyncSession,
    loja: Loja,
    *,
    fornecedor_id: uuid.UUID | None,
    documento: str | None,
    itens: list[tuple[uuid.UUID, Decimal, Decimal]],
    validades: dict[uuid.UUID, tuple[date, str | None]] | None = None,
    vencimento: date | None,
    pago: bool,
    forma_pagamento: str | None,
    observacao: str | None,
    usuario_id: uuid.UUID,
) -> tuple[ContaPagar | None, list[Insumo], list[estoque.Resultado]]:
    """`itens`: (insumo_id, quantidade, custo total). Gera a conta a pagar
    (ou já paga) quando o total é maior que zero."""
    fornecedor = await obter_fornecedor(db, loja.id, fornecedor_id) if fornecedor_id else None
    if len({i for i, _, _ in itens}) != len(itens):
        raise ErroApi("insumo_repetido", "Cada insumo aparece uma vez na compra.", 422)
    total = sum((c for _, _, c in itens), ZERO)
    conta: ContaPagar | None = None
    if total > 0:
        nome = fornecedor.nome if fornecedor else "Compra"
        conta = ContaPagar(
            loja_id=loja.id,
            fornecedor_id=fornecedor.id if fornecedor else None,
            descricao=(f"{nome} · nota {documento}" if documento else nome)[:120],
            documento=documento,
            valor=total,
            vencimento=vencimento or hoje(loja),
            status="paga" if pago else "aberta",
            pago_em=datetime.now(UTC) if pago else None,
            pago_por=usuario_id if pago else None,
            forma_pagamento=forma_pagamento if pago else None,
            observacao=observacao,
            criada_por=usuario_id,
        )
        db.add(conta)
        await db.flush()
    insumos: list[Insumo] = []
    resultados: list[estoque.Resultado] = []
    motivo = f"Compra{' · ' + fornecedor.nome if fornecedor else ''}"
    if documento:
        motivo += f" · nota {documento}"
    for insumo_id, qtd, custo in itens:
        ins, r = await estoque.movimentar(
            db,
            loja_id=loja.id,
            insumo_id=insumo_id,
            tipo="entrada",
            quantidade=qtd,
            motivo=motivo[:200],
            usuario_id=usuario_id,
            custo=custo,
            conta_pagar_id=conta.id if conta else None,
            validade=(validades or {}).get(insumo_id, (None, None))[0],
            lote=(validades or {}).get(insumo_id, (None, None))[1],
        )
        if fornecedor:
            ins.fornecedor_id = fornecedor.id
        insumos.append(ins)
        resultados.append(r)
    registrar(
        db,
        loja.id,
        "estoque.compra",
        ref_tabela="conta_pagar" if conta else None,
        ref_id=conta.id if conta else None,
        usuario_id=usuario_id,
        dados={
            "fornecedor": fornecedor.nome if fornecedor else None,
            "itens": len(itens),
            "total": str(total),
        },
    )
    return conta, insumos, resultados


async def itens_da_conta(
    db: AsyncSession, loja_id: uuid.UUID, conta_id: uuid.UUID
) -> list[dict[str, Any]]:
    linhas = await db.execute(
        select(MovimentoEstoque, Insumo)
        .join(
            Insumo,
            and_(
                Insumo.loja_id == MovimentoEstoque.loja_id, Insumo.id == MovimentoEstoque.insumo_id
            ),
        )
        .where(MovimentoEstoque.loja_id == loja_id, MovimentoEstoque.conta_pagar_id == conta_id)
        .order_by(Insumo.nome)
    )
    return [
        {
            "insumo_id": str(i.id),
            "insumo": i.nome,
            "unidade": i.unidade,
            "quantidade": numero(m.quantidade),
            "custo": str(m.custo) if m.custo is not None else None,
        }
        for m, i in linhas
    ]


# --- Sugestão de compra ---------------------------------------------------------------


def _arredondar_para_cima(v: Decimal, unidade: str) -> Decimal:
    if v <= 0:
        return Decimal("0")
    if unidade == "un":
        return Decimal(math.ceil(v))
    return v.quantize(Decimal("0.001"), rounding=ROUND_CEILING)


async def sugestao(
    db: AsyncSession, loja: Loja, *, semanas: int, dias: int, agora: datetime | None = None
) -> dict[str, Any]:
    """Consumo médio por dia nas últimas `semanas` (vendas e perdas, já
    descontados os estornos) e quanto comprar para `dias` mais o mínimo."""
    agora = agora or datetime.now(UTC)
    inicio = agora - timedelta(weeks=semanas)
    consumo = func.coalesce(
        -func.sum(MovimentoEstoque.quantidade).filter(
            MovimentoEstoque.tipo.in_(("baixa", "estorno", "perda")),
            MovimentoEstoque.criado_em >= inicio,
        ),
        Decimal("0"),
    )
    linhas = await db.execute(
        select(Insumo, Fornecedor, consumo)
        .outerjoin(
            MovimentoEstoque,
            and_(
                MovimentoEstoque.loja_id == Insumo.loja_id, MovimentoEstoque.insumo_id == Insumo.id
            ),
        )
        .outerjoin(
            Fornecedor,
            and_(Fornecedor.loja_id == Insumo.loja_id, Fornecedor.id == Insumo.fornecedor_id),
        )
        .where(Insumo.loja_id == loja.id, Insumo.ativo.is_(True))
        .group_by(Insumo.id, Fornecedor.id)
        .order_by(Fornecedor.nome.nulls_last(), Insumo.nome)
    )
    total_dias = Decimal(semanas * 7)
    itens = []
    custo_total = ZERO
    for ins, forn, cons in linhas:
        cons = max(Decimal(cons or 0), Decimal("0"))
        media = cons / total_dias
        alvo = media * dias + ins.estoque_minimo
        sugerido = _arredondar_para_cima(alvo - ins.saldo, ins.unidade)
        if sugerido <= 0:
            continue
        custo = (
            (sugerido * ins.ultimo_custo).quantize(Decimal("0.01"))
            if ins.ultimo_custo is not None
            else None
        )
        if custo is not None:
            custo_total += custo
        dias_restantes = (
            int(ins.saldo / media) if media > 0 and ins.saldo > 0 else (0 if media > 0 else None)
        )
        itens.append(
            {
                "insumo_id": str(ins.id),
                "insumo": ins.nome,
                "unidade": ins.unidade,
                "saldo": numero(ins.saldo),
                "estoque_minimo": numero(ins.estoque_minimo),
                "consumo_periodo": numero(cons.quantize(Decimal("0.001"))),
                "consumo_dia": numero(media.quantize(Decimal("0.001"))),
                "dias_restantes": dias_restantes,
                "sugerido": numero(sugerido),
                "ultimo_custo": str(ins.ultimo_custo) if ins.ultimo_custo is not None else None,
                "custo_estimado": str(custo) if custo is not None else None,
                "fornecedor_id": str(forn.id) if forn else None,
                "fornecedor": forn.nome if forn else None,
            }
        )
    return {
        "semanas": semanas,
        "dias": dias,
        "itens": itens,
        "custo_estimado": str(custo_total),
    }
