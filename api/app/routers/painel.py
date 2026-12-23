"""Painel da cozinha: pedidos em produção, por setor de preparo."""

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Impressora, Loja, Pedido, PedidoItem, PontoAtendimento, Sessao
from app.perfis import AREAS
from app.services.operacao import pausa_ate
from app.services.pedido import mudar_status
from app.services.sessao import config_da_loja
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/painel", tags=["painel da cozinha"])
painel = exigir_perfil(*AREAS["painel"])

SETORES = ("cozinha", "chapa", "bar", "balcao")
# Pronto continua visível um tempo (até o salão entregar ou sair da fila).
PRONTO_VISIVEL = timedelta(hours=2)

Setor = Literal["cozinha", "chapa", "bar", "balcao"]


class StatusEntrada(BaseModel):
    status: Literal["recebido", "em_preparo", "pronto", "entregue"]


def _item(i: PedidoItem) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "nome": i.nome_snapshot,
        "quantidade": str(i.quantidade),
        "unidade": i.unidade,
        "adicionais": [a["nome"] for a in i.adicionais_snapshot],
        "inclui": [f"{c['quantidade']}x {c['nome']}" for c in (i.componentes or [])],
        "observacao": i.observacao,
        "setor_preparo": i.setor_preparo,
    }


async def _montar(
    db: AsyncSession,
    loja_id: uuid.UUID,
    pedidos: list[tuple[Pedido, Sessao, PontoAtendimento]],
    setor: str | None,
) -> list[dict[str, Any]]:
    if not pedidos:
        return []
    itens: dict[uuid.UUID, list[PedidoItem]] = defaultdict(list)
    for i in await db.scalars(
        select(PedidoItem)
        .where(
            PedidoItem.loja_id == loja_id,
            PedidoItem.pedido_id.in_([p.id for p, _, _ in pedidos]),
            PedidoItem.status == "normal",
            PedidoItem.setor_preparo != "nenhum",  # bebida pronta não vai à cozinha
        )
        .order_by(PedidoItem.criado_em)
    ):
        itens[i.pedido_id].append(i)
    saida = []
    for p, s, ponto in pedidos:
        todos = itens.get(p.id, [])
        do_setor = [i for i in todos if setor is None or i.setor_preparo == setor]
        if not do_setor:
            continue
        saida.append(
            {
                "id": str(p.id),
                "numero": p.numero,
                "status": p.status,
                "origem": p.origem,
                "ponto": {"tipo": ponto.tipo, "identificador": ponto.identificador},
                "nome_cliente": p.nome_cliente or s.nome_cliente,
                "urgente": p.urgente,
                # Pedido online: a cozinha só precisa saber se é entrega ou retirada.
                "entrega": (
                    {
                        k: s.entrega.get(k)
                        # Agendado: fica fora da fila até a hora de preparar.
                        for k in ("modalidade", "bairro", "agendado_para", "preparar_em")
                        if k in ("modalidade", "bairro") or s.entrega.get(k)
                    }
                    if s.entrega
                    else None
                ),
                "observacao": p.observacao,
                "criado_em": p.criado_em.isoformat(),
                "preparo_em": p.preparo_em.isoformat() if p.preparo_em else None,
                "pronto_em": p.pronto_em.isoformat() if p.pronto_em else None,
                "setores": sorted({i.setor_preparo for i in todos}),
                "itens": [_item(i) for i in do_setor],
            }
        )
    return saida


def _consulta(loja_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return (
        select(Pedido, Sessao, PontoAtendimento)
        .join(Sessao, and_(Sessao.loja_id == Pedido.loja_id, Sessao.id == Pedido.sessao_id))
        .join(
            PontoAtendimento,
            and_(
                PontoAtendimento.loja_id == Sessao.loja_id,
                PontoAtendimento.id == Sessao.ponto_id,
            ),
        )
        .where(Pedido.loja_id == loja_id)
    )


@router.get("/pedidos")
async def listar(
    setor: Setor | None = Query(default=None),
    ator: Principal = Depends(painel),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Pedidos recebidos, em preparo e prontos (das últimas 2 h), mais antigos primeiro."""
    corte = datetime.now(UTC) - PRONTO_VISIVEL
    linhas = (
        await db.execute(
            _consulta(ator.loja_id)
            .where(
                or_(
                    Pedido.status.in_(("recebido", "em_preparo")),
                    and_(Pedido.status == "pronto", Pedido.pronto_em >= corte),
                )
            )
            .order_by(Pedido.criado_em)
        )
    ).all()
    loja = await db.get(Loja, ator.loja_id)
    cfg = config_da_loja(loja)
    pausa = pausa_ate(loja)
    return {
        "pedidos": await _montar(db, ator.loja_id, [tuple(r) for r in linhas], setor),
        "alerta_amarelo_min": int(cfg.get("cozinha_alerta_amarelo_min") or 10),
        "alerta_vermelho_min": int(cfg.get("cozinha_alerta_vermelho_min") or 20),
        "setores": list(SETORES),
        "agora": datetime.now(UTC).isoformat(),
        "pausada_ate": pausa.isoformat() if pausa else None,
        # Impressoras térmicas (agente local) ativas: o painel mostra "reimprimir".
        "impressoras": await db.scalar(
            select(func.count())
            .select_from(Impressora)
            .where(Impressora.loja_id == ator.loja_id, Impressora.ativo.is_(True))
        ),
    }


@router.patch("/pedidos/{pedido_id}")
async def mudar(
    pedido_id: uuid.UUID,
    entrada: StatusEntrada,
    setor: Setor | None = Query(default=None),
    ator: Principal = Depends(painel),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    pedido = await db.scalar(
        select(Pedido).where(Pedido.loja_id == ator.loja_id, Pedido.id == pedido_id)
    )
    if pedido is None or pedido.status in (
        "aguardando_confirmacao",
        "aguardando_pagamento",
        "cancelado",
    ):
        raise ErroApi("nao_encontrado", "Pedido não encontrado no painel.", 404)
    await mudar_status(
        db, pedido=pedido, novo=entrada.status, perfil=ator.perfil, usuario_id=ator.usuario_id
    )
    linha = (await db.execute(_consulta(ator.loja_id).where(Pedido.id == pedido_id))).one()
    montado = await _montar(db, ator.loja_id, [tuple(linha)], setor)
    return montado[0] if montado else {"id": str(pedido_id), "status": pedido.status, "itens": []}
