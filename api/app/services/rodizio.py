"""Rodízio: preço por pessoa (adulto e criança), com pedidos lançados sem
cobrar item a item.

A mesa entra no rodízio pelo atendente ou caixa, com o número de adultos e
crianças. O valor (pessoas × preço) fica gravado na conta naquele momento:
mudar o preço do rodízio depois não mexe nas mesas abertas. Enquanto a mesa
está no rodízio, os produtos das categorias incluídas saem a R$ 0 (os
adicionais continuam cobrados) e o item fica marcado como "rodízio".
"""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Categoria, Loja, Pedido, PedidoItem, PontoAtendimento, Rodizio, Sessao
from app.schemas.comum import arredondar
from app.services.eventos import registrar
from app.services.sessao import recalcular_sessao, sessao_para_pedido


def saida(r: Rodizio) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "nome": r.nome,
        "preco_adulto": str(r.preco_adulto),
        "preco_crianca": str(r.preco_crianca) if r.preco_crianca is not None else None,
        "categorias": list(r.categorias or []),
        "ativo": r.ativo,
    }


async def obter(db: AsyncSession, loja_id: uuid.UUID, rodizio_id: uuid.UUID) -> Rodizio:
    r = await db.scalar(select(Rodizio).where(Rodizio.loja_id == loja_id, Rodizio.id == rodizio_id))
    if r is None:
        raise ErroApi("rodizio_nao_encontrado", "Rodízio não encontrado.", 404)
    return r


async def validar_categorias(
    db: AsyncSession, loja_id: uuid.UUID, categorias: list[uuid.UUID]
) -> list[str]:
    ids = set(categorias)
    achadas = set(
        await db.scalars(
            select(Categoria.id).where(Categoria.loja_id == loja_id, Categoria.id.in_(ids))
        )
    )
    if ids - achadas:
        raise ErroApi("categoria_nao_encontrada", "Uma das categorias não existe.", 422)
    return sorted(str(i) for i in ids)


async def categorias_incluidas(
    db: AsyncSession, loja_id: uuid.UUID, rodizio_id: uuid.UUID
) -> set[str]:
    cats = await db.scalar(
        select(Rodizio.categorias).where(Rodizio.loja_id == loja_id, Rodizio.id == rodizio_id)
    )
    return {str(c) for c in (cats or [])}


async def resumo_da_sessao(db: AsyncSession, sessao: Sessao) -> dict[str, Any] | None:
    if not sessao.rodizio_id:
        return None
    r = await db.scalar(
        select(Rodizio).where(Rodizio.loja_id == sessao.loja_id, Rodizio.id == sessao.rodizio_id)
    )
    if r is None:
        return None
    return {
        "id": str(r.id),
        "nome": r.nome,
        "adultos": sessao.rodizio_adultos,
        "criancas": sessao.rodizio_criancas,
        "valor": str(sessao.rodizio_valor),
        "categorias": list(r.categorias or []),
    }


def valor(r: Rodizio, adultos: int, criancas: int) -> Decimal:
    if criancas and r.preco_crianca is None:
        raise ErroApi("sem_preco_crianca", f"O rodízio {r.nome} não tem preço de criança.", 422)
    return arredondar(r.preco_adulto * adultos + (r.preco_crianca or Decimal("0")) * criancas)


async def _itens_no_rodizio(db: AsyncSession, sessao: Sessao) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(PedidoItem)
            .join(
                Pedido,
                and_(Pedido.loja_id == PedidoItem.loja_id, Pedido.id == PedidoItem.pedido_id),
            )
            .where(
                Pedido.loja_id == sessao.loja_id,
                Pedido.sessao_id == sessao.id,
                Pedido.status != "cancelado",
                PedidoItem.status == "normal",
                PedidoItem.rodizio.is_(True),
            )
        )
        or 0
    )


async def definir(
    db: AsyncSession,
    *,
    loja: Loja,
    ponto: PontoAtendimento,
    sessao: Sessao | None,
    rodizio_id: uuid.UUID | None,
    adultos: int,
    criancas: int,
    usuario_id: uuid.UUID,
) -> Sessao:
    """Põe a mesa no rodízio (abrindo a conta se preciso), muda as pessoas ou
    tira do rodízio (só se nenhum item foi lançado como rodízio)."""
    from app.services.atendimento import avisar_sessao, exigir_ativa

    if ponto.tipo != "mesa":
        raise ErroApi("rodizio_so_mesa", "Rodízio é só para mesas.", 409)
    if rodizio_id is None:
        if sessao is None or not sessao.rodizio_id:
            raise ErroApi("sem_rodizio", "Esta mesa não está no rodízio.", 409)
        sessao = await sessao_para_pedido(db, ponto, sessao)  # trava e confere
        exigir_ativa(sessao)
        if await _itens_no_rodizio(db, sessao):
            raise ErroApi(
                "rodizio_com_itens",
                "Já há itens lançados no rodízio. Cancele os itens antes de tirar o rodízio.",
                409,
            )
        anterior = sessao.rodizio_id
        sessao.rodizio_id = None
        sessao.rodizio_adultos = sessao.rodizio_criancas = 0
        sessao.rodizio_valor = Decimal("0.00")
        acao, dados = "sessao.rodizio_removido", {"rodizio_id": str(anterior)}
    else:
        r = await obter(db, loja.id, rodizio_id)
        if adultos + criancas < 1:
            raise ErroApi("pessoas_invalidas", "Informe ao menos 1 pessoa.", 422)
        sessao = await sessao_para_pedido(db, ponto, sessao)  # abre, trava e confere
        exigir_ativa(sessao)
        if not r.ativo and sessao.rodizio_id != r.id:
            raise ErroApi("rodizio_inativo", "Este rodízio está desligado.", 409)
        if sessao.rodizio_id and sessao.rodizio_id != r.id and await _itens_no_rodizio(db, sessao):
            raise ErroApi(
                "rodizio_com_itens",
                "Já há itens lançados no rodízio atual. Ajuste só as pessoas.",
                409,
            )
        sessao.rodizio_id = r.id
        sessao.rodizio_adultos = adultos
        sessao.rodizio_criancas = criancas
        sessao.rodizio_valor = valor(r, adultos, criancas)
        if sessao.pessoas is None or sessao.pessoas < adultos + criancas:
            sessao.pessoas = min(99, adultos + criancas)
        acao = "sessao.rodizio"
        dados = {
            "rodizio": r.nome,
            "adultos": adultos,
            "criancas": criancas,
            "valor": str(sessao.rodizio_valor),
        }
    await recalcular_sessao(db, sessao, loja, ponto.tipo)
    if sessao.total_pago > sessao.total:
        raise ErroApi(
            "pago_maior_que_total",
            "Já foi pago mais do que o novo total. Estorne um pagamento antes.",
            409,
        )
    registrar(
        db, loja.id, acao, ref_tabela="sessao", ref_id=sessao.id, usuario_id=usuario_id, dados=dados
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    return sessao
