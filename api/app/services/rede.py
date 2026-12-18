"""Filiais: lojas do mesmo dono numa rede, com relatório somado.

A rede é da plataforma: o superadmin cria e liga as lojas. O dono de
qualquer loja da rede vê as lojas e o relatório de todas juntas. Cada loja
é lida na sua própria sessão com RLS (a mesma consulta do relatório da loja).
"""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.erros import ErroApi
from app.models import Loja, Rede
from app.services import relatorios
from app.tenancy import ativar_loja

CAMPOS_SOMA = ("vendas", "valor_cancelado")
CAMPOS_CONTAGEM = ("pedidos", "contas_fechadas", "itens_cancelados")


async def da_loja(db: AsyncSession, loja_id: uuid.UUID) -> tuple[Rede, list[Loja]]:
    """`db` sem RLS (sessão de sistema)."""
    rede_id = await db.scalar(select(Loja.rede_id).where(Loja.id == loja_id))
    if rede_id is None:
        raise ErroApi("sem_rede", "Esta loja não faz parte de uma rede de filiais.", 404)
    rede = await db.get(Rede, rede_id)
    lojas = list(await db.scalars(select(Loja).where(Loja.rede_id == rede_id).order_by(Loja.nome)))
    return rede, lojas  # type: ignore[return-value]


def loja_saida(loja: Loja) -> dict[str, Any]:
    return {"id": str(loja.id), "nome": loja.nome, "slug": loja.slug, "ativo": loja.ativo}


async def _resumo_da_loja(loja: Loja, de: Any, ate: Any) -> dict[str, Any]:
    async with SessionLocal() as s:
        await ativar_loja(s, loja.id)
        p = relatorios.periodo(de, ate, loja.fuso)
        corpo = await relatorios.resumo(s, loja.id, p)
        corpo["pagamentos"] = await relatorios.por_pagamento(s, loja.id, p)
        await s.rollback()
        return corpo


async def relatorio(lojas: list[Loja], de: Any, ate: Any) -> dict[str, Any]:
    por_loja = []
    total: dict[str, Any] = {c: Decimal("0.00") for c in CAMPOS_SOMA} | dict.fromkeys(
        CAMPOS_CONTAGEM, 0
    )
    soma_contas = Decimal("0.00")
    pagamentos: dict[str, dict[str, Any]] = {}
    periodo = None
    for loja in lojas:
        r = await _resumo_da_loja(loja, de, ate)
        periodo = periodo or {"de": r["de"], "ate": r["ate"]}
        por_loja.append({"loja": loja_saida(loja), **r})
        for c in CAMPOS_SOMA:
            total[c] += Decimal(r[c])
        for c in CAMPOS_CONTAGEM:
            total[c] += r[c]
        soma_contas += Decimal(r["total_contas"])
        for pg in r["pagamentos"]:
            acc = pagamentos.setdefault(
                pg["nome"], {"nome": pg["nome"], "quantidade": 0, "total": Decimal("0.00")}
            )
            acc["quantidade"] += pg["quantidade"]
            acc["total"] += Decimal(pg["total"])
    n = total["contas_fechadas"]
    total_saida = {
        **{c: str(total[c]) for c in CAMPOS_SOMA},
        **{c: total[c] for c in CAMPOS_CONTAGEM},
        "total_contas": str(soma_contas),
        "ticket_medio": str((soma_contas / n).quantize(Decimal("0.01")) if n else Decimal("0.00")),
        "pagamentos": [
            {**v, "total": str(v["total"])}
            for v in sorted(pagamentos.values(), key=lambda v: -v["total"])
        ],
    }
    return {**(periodo or {}), "total": total_saida, "lojas": por_loja}
