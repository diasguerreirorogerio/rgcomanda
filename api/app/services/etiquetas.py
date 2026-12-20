"""Etiquetas de produção: nome, data de preparo, validade, conservação, lote e
responsável, como a vigilância sanitária pede para o que é preparado e guardado.

A cozinha escolhe o produto (ou um insumo, ou escreve o nome), a validade vem
do cadastro do produto (`validade_horas`) e pode ser trocada na hora. A
etiqueta sai na impressora térmica pelo agente local (fila `pendente`) ou é
impressa no navegador.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Etiqueta, Impressora, Insumo, Loja, Produto

JANELA = timedelta(hours=6)  # etiqueta pendente mais velha não sai mais sozinha
VALIDADE_PADRAO_H = 72


def saida(e: Etiqueta, fuso: str) -> dict[str, Any]:
    tz = ZoneInfo(fuso)
    return {
        "id": str(e.id),
        "nome": e.nome,
        "produto_id": str(e.produto_id) if e.produto_id else None,
        "insumo_id": str(e.insumo_id) if e.insumo_id else None,
        "preparado_em": e.preparado_em.isoformat(),
        "validade_em": e.validade_em.isoformat(),
        "preparo": e.preparado_em.astimezone(tz).strftime("%d/%m/%Y %H:%M"),
        "validade": e.validade_em.astimezone(tz).strftime("%d/%m/%Y %H:%M"),
        "conservacao": e.conservacao,
        "lote": e.lote,
        "responsavel": e.responsavel,
        "copias": e.copias,
        "impressora_id": str(e.impressora_id) if e.impressora_id else None,
        "status": e.status,
        "impressa_em": e.impressa_em.isoformat() if e.impressa_em else None,
    }


async def criar(
    db: AsyncSession,
    loja: Loja,
    *,
    responsavel: str,
    usuario_id: uuid.UUID,
    produto_id: uuid.UUID | None = None,
    insumo_id: uuid.UUID | None = None,
    nome: str | None = None,
    preparado_em: datetime | None = None,
    validade_horas: int | None = None,
    conservacao: str | None = None,
    lote: str | None = None,
    copias: int = 1,
    impressora_id: uuid.UUID | None = None,
    no_navegador: bool = False,
) -> Etiqueta:
    agora = datetime.now(UTC)
    preparado_em = preparado_em or agora
    if preparado_em.tzinfo is None:
        preparado_em = preparado_em.replace(tzinfo=ZoneInfo(loja.fuso))
    if preparado_em > agora + timedelta(hours=1):
        raise ErroApi("preparo_no_futuro", "A data de preparo não pode ser no futuro.", 422)
    sugerida: int | None = None
    if produto_id is not None:
        produto = await db.scalar(
            select(Produto).where(Produto.loja_id == loja.id, Produto.id == produto_id)
        )
        if produto is None:
            raise ErroApi("nao_encontrado", "Produto não encontrado.", 404)
        nome = nome or produto.nome
        sugerida = produto.validade_horas
    if insumo_id is not None:
        insumo = await db.scalar(
            select(Insumo).where(Insumo.loja_id == loja.id, Insumo.id == insumo_id)
        )
        if insumo is None:
            raise ErroApi("nao_encontrado", "Insumo não encontrado.", 404)
        nome = nome or insumo.nome
    nome = " ".join((nome or "").split())
    if len(nome) < 2:
        raise ErroApi("nome_invalido", "Informe o que vai na etiqueta.", 422)
    horas = validade_horas or sugerida or VALIDADE_PADRAO_H
    if impressora_id is not None:
        imp = await db.scalar(
            select(Impressora).where(Impressora.loja_id == loja.id, Impressora.id == impressora_id)
        )
        if imp is None or not imp.ativo:
            raise ErroApi("impressora_invalida", "Escolha uma impressora ativa.", 422)
    e = Etiqueta(
        loja_id=loja.id,
        produto_id=produto_id,
        insumo_id=insumo_id,
        nome=nome[:80],
        preparado_em=preparado_em,
        validade_em=preparado_em + timedelta(hours=horas),
        conservacao=(conservacao or "").strip()[:40] or None,
        lote=(lote or "").strip()[:30] or None,
        responsavel=responsavel[:60],
        copias=copias,
        impressora_id=impressora_id,
        status="impressa" if no_navegador else "pendente",
        impressa_em=agora if no_navegador else None,
        criado_por=usuario_id,
    )
    db.add(e)
    await db.flush()
    return e


async def pendentes_do_agente(
    db: AsyncSession, loja: Loja, impressora: Impressora
) -> list[Etiqueta]:
    """Pega as etiquetas sem impressora definida para esta impressora (para duas
    impressoras não imprimirem a mesma) e devolve as pendentes dela."""
    corte = max(datetime.now(UTC) - JANELA, impressora.criado_em)
    livres = (
        select(Etiqueta.id)
        .where(
            Etiqueta.loja_id == loja.id,
            Etiqueta.status == "pendente",
            Etiqueta.impressora_id.is_(None),
            Etiqueta.criado_em >= corte,
        )
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    await db.execute(
        update(Etiqueta)
        .where(Etiqueta.id.in_(livres))
        .values(impressora_id=impressora.id)
        .execution_options(synchronize_session=False)
    )
    return list(
        await db.scalars(
            select(Etiqueta)
            .where(
                Etiqueta.loja_id == loja.id,
                Etiqueta.status == "pendente",
                Etiqueta.impressora_id == impressora.id,
                Etiqueta.criado_em >= corte,
            )
            .order_by(Etiqueta.criado_em)
            .limit(30)
        )
    )


async def confirmar(
    db: AsyncSession, loja: Loja, impressora: Impressora, ids: set[uuid.UUID]
) -> int:
    if not ids:
        return 0
    r = await db.execute(
        update(Etiqueta)
        .where(
            Etiqueta.loja_id == loja.id,
            Etiqueta.id.in_(ids),
            Etiqueta.impressora_id == impressora.id,
            Etiqueta.status == "pendente",
        )
        .values(status="impressa", impressa_em=datetime.now(UTC))
        .execution_options(synchronize_session=False)
    )
    return r.rowcount or 0
