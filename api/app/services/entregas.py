"""Entregadores: passar o pedido de entrega a um motoboy e acertar no fim do dia.

A entrega nasce quando o caixa (ou gerente) escolhe o entregador de um pedido
online com modalidade "entrega". A taxa do entregador é a `taxa_padrao` dele
ou, sem ela, a taxa de entrega cobrada do cliente. No acerto, a loja paga as
entregas concluídas e ainda não acertadas daquele dia.
"""

import secrets
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Entrega, Entregador, Loja, Sessao
from app.services import online
from app.services.eventos import publicar, registrar

ZERO = Decimal("0.00")
# Para onde cada status pode ir.
TRANSICOES = {
    "atribuida": ("saiu", "entregue", "cancelada"),
    "saiu": ("entregue", "cancelada"),
    "entregue": (),
    "cancelada": (),
}


def _dia(loja: Loja, dia: date) -> tuple[datetime, datetime]:
    ini = datetime.combine(dia, time.min, tzinfo=ZoneInfo(loja.fuso))
    return ini, ini + timedelta(days=1)


def hoje(loja: Loja) -> date:
    return datetime.now(ZoneInfo(loja.fuso)).date()


def saida_entregador(e: Entregador) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "nome": e.nome,
        "telefone": e.telefone,
        "taxa_padrao": str(e.taxa_padrao) if e.taxa_padrao is not None else None,
        "ativo": e.ativo,
    }


def _resumo_sessao(s: Sessao) -> dict[str, Any]:
    entrega = online.resumo(s.entrega) or {}
    pendente = max(ZERO, s.total - s.total_pago)
    return {
        "id": str(s.id),
        "status": s.status,
        "aberta_em": s.aberta_em.isoformat() if s.aberta_em else None,
        "cliente": entrega.get("nome") or s.nome_cliente,
        "telefone": entrega.get("telefone"),
        "endereco": entrega.get("endereco"),
        "complemento": entrega.get("complemento"),
        "bairro": entrega.get("bairro"),
        "referencia": entrega.get("referencia"),
        "total": str(s.total),
        "taxa_entrega": str(s.taxa_entrega),
        "pendente": str(pendente),
        **online.pagamento_combinado(entrega, pendente),
    }


def saida(e: Entrega, entregador: Entregador | None, sessao: Sessao | None) -> dict[str, Any]:
    return {
        "id": str(e.id),
        "status": e.status,
        "taxa": str(e.taxa),
        "criado_em": e.criado_em.isoformat() if e.criado_em else None,
        "saiu_em": e.saiu_em.isoformat() if e.saiu_em else None,
        "entregue_em": e.entregue_em.isoformat() if e.entregue_em else None,
        "acertada_em": e.acertada_em.isoformat() if e.acertada_em else None,
        "entregador": {"id": str(entregador.id), "nome": entregador.nome} if entregador else None,
        "sessao": _resumo_sessao(sessao) if sessao else None,
        "rastreio_url": _url("acompanhar", e.rastreio_token),
        "entregador_url": _url("entregador", e.entregador_token),
        "posicao_em": e.posicao_em.isoformat() if e.posicao_em else None,
    }


def _url(caminho: str, token: str | None) -> str | None:
    from app.config import get_settings

    if not token:
        return None
    return f"{get_settings().public_base_url.rstrip('/')}/{caminho}/{token}"


async def obter_entregador(
    db: AsyncSession, loja_id: uuid.UUID, entregador_id: uuid.UUID
) -> Entregador:
    e = await db.scalar(
        select(Entregador).where(Entregador.loja_id == loja_id, Entregador.id == entregador_id)
    )
    if e is None:
        raise ErroApi("entregador_nao_encontrado", "Entregador não encontrado.", 404)
    return e


async def obter(db: AsyncSession, loja_id: uuid.UUID, entrega_id: uuid.UUID) -> Entrega:
    e = await db.scalar(
        select(Entrega)
        .where(Entrega.loja_id == loja_id, Entrega.id == entrega_id)
        .with_for_update()
    )
    if e is None:
        raise ErroApi("nao_encontrado", "Entrega não encontrada.", 404)
    return e


def _eh_entrega(s: Sessao) -> bool:
    return bool(s.entrega) and (s.entrega or {}).get("modalidade") == "entrega"


async def atribuir(
    db: AsyncSession,
    loja: Loja,
    *,
    sessao_id: uuid.UUID,
    entregador_id: uuid.UUID,
    taxa: Decimal | None,
    usuario_id: uuid.UUID | None,
) -> Entrega:
    sessao = await db.scalar(
        select(Sessao).where(Sessao.loja_id == loja.id, Sessao.id == sessao_id).with_for_update()
    )
    if sessao is None:
        raise ErroApi("sessao_nao_encontrada", "Pedido não encontrado.", 404)
    if not _eh_entrega(sessao):
        raise ErroApi("nao_e_entrega", "Este pedido não é para entrega.", 409)
    if sessao.status == "cancelada":
        raise ErroApi("sessao_cancelada", "Este pedido foi cancelado.", 409)
    entregador = await obter_entregador(db, loja.id, entregador_id)
    if not entregador.ativo:
        raise ErroApi("entregador_inativo", "Este entregador está desativado.", 409)

    if taxa is None:
        taxa = entregador.taxa_padrao if entregador.taxa_padrao is not None else sessao.taxa_entrega

    atual = await db.scalar(
        select(Entrega)
        .where(
            Entrega.loja_id == loja.id,
            Entrega.sessao_id == sessao.id,
            Entrega.status != "cancelada",
        )
        .with_for_update()
    )
    if atual is not None:
        if atual.status != "atribuida":
            raise ErroApi(
                "entrega_em_andamento",
                "Este pedido já saiu para entrega. Cancele a entrega para trocar.",
                409,
            )
        # Ainda não saiu: troca o entregador.
        atual.entregador_id = entregador.id
        atual.taxa = taxa
        atual.atribuida_por = usuario_id
        # O link do entregador anterior para de valer; o do cliente continua.
        atual.entregador_token = secrets.token_urlsafe(24)
        atual.rastreio_token = atual.rastreio_token or secrets.token_urlsafe(18)
        entrega = atual
    else:
        entrega = Entrega(
            loja_id=loja.id,
            sessao_id=sessao.id,
            entregador_id=entregador.id,
            taxa=taxa,
            atribuida_por=usuario_id,
            rastreio_token=secrets.token_urlsafe(18),
            entregador_token=secrets.token_urlsafe(24),
        )
        db.add(entrega)
    await db.flush()
    registrar(
        db,
        loja.id,
        "entrega.atribuida",
        ref_tabela="entrega",
        ref_id=entrega.id,
        usuario_id=usuario_id,
        dados={"entregador": entregador.nome, "taxa": str(entrega.taxa)},
    )
    return entrega


async def mudar_status(
    db: AsyncSession,
    loja: Loja,
    entrega: Entrega,
    novo: str,
    usuario_id: uuid.UUID | None,
) -> Entrega:
    if novo not in TRANSICOES.get(entrega.status, ()):
        raise ErroApi(
            "transicao_invalida",
            f"Não dá para passar de {entrega.status} para {novo}.",
            409,
        )
    agora = datetime.now(UTC)
    if novo == "saiu":
        entrega.saiu_em = agora
    elif novo == "entregue":
        entrega.saiu_em = entrega.saiu_em or agora
        entrega.entregue_em = agora
    elif novo == "cancelada":
        entrega.cancelada_em = agora
    entrega.status = novo
    if novo in ("entregue", "cancelada"):
        # Acabou a entrega: a posição do entregador não fica guardada.
        entrega.lat = entrega.lng = entrega.precisao_m = entrega.posicao_em = None
    await db.flush()
    if novo == "saiu":
        from app.services import rastreio

        await rastreio.avisar_saida(db, loja, entrega)
    registrar(
        db,
        loja.id,
        f"entrega.{novo}",
        ref_tabela="entrega",
        ref_id=entrega.id,
        usuario_id=usuario_id,
    )
    return entrega


async def do_dia(db: AsyncSession, loja: Loja, dia: date) -> dict[str, Any]:
    """Entregas do dia e os pedidos de entrega ainda sem entregador."""
    ini, fim = _dia(loja, dia)
    linhas = await db.execute(
        select(Entrega, Entregador, Sessao)
        .join(
            Entregador,
            and_(Entregador.loja_id == Entrega.loja_id, Entregador.id == Entrega.entregador_id),
        )
        .join(Sessao, and_(Sessao.loja_id == Entrega.loja_id, Sessao.id == Entrega.sessao_id))
        .where(Entrega.loja_id == loja.id, Entrega.criado_em >= ini, Entrega.criado_em < fim)
        .order_by(Entrega.criado_em)
    )
    entregas = [saida(e, ent, s) for e, ent, s in linhas]

    com_entrega = select(Entrega.sessao_id).where(
        Entrega.loja_id == loja.id, Entrega.status != "cancelada"
    )
    sem = await db.scalars(
        select(Sessao)
        .where(
            Sessao.loja_id == loja.id,
            Sessao.entrega["modalidade"].astext == "entrega",
            Sessao.status != "cancelada",
            Sessao.aberta_em >= ini,
            Sessao.aberta_em < fim,
            Sessao.id.not_in(com_entrega),
        )
        .order_by(Sessao.aberta_em)
    )
    return {
        "dia": dia.isoformat(),
        "sem_entregador": [_resumo_sessao(s) for s in sem],
        "entregas": entregas,
    }


async def acerto(db: AsyncSession, loja: Loja, dia: date) -> list[dict[str, Any]]:
    """Quanto a loja deve a cada entregador pelas entregas concluídas no dia."""
    ini, fim = _dia(loja, dia)
    pendente = func.coalesce(func.sum(Entrega.taxa).filter(Entrega.acertada_em.is_(None)), ZERO)
    linhas = await db.execute(
        select(
            Entregador.id,
            Entregador.nome,
            func.count(Entrega.id),
            func.coalesce(func.sum(Entrega.taxa), ZERO),
            pendente,
        )
        .join(
            Entrega,
            and_(Entrega.loja_id == Entregador.loja_id, Entrega.entregador_id == Entregador.id),
        )
        .where(
            Entregador.loja_id == loja.id,
            Entrega.status == "entregue",
            Entrega.entregue_em >= ini,
            Entrega.entregue_em < fim,
        )
        .group_by(Entregador.id, Entregador.nome)
        .order_by(Entregador.nome)
    )
    return [
        {
            "entregador_id": str(eid),
            "entregador": nome,
            "entregas": qtd,
            "total": str(total),
            "a_acertar": str(pend),
            "acertado": str(Decimal(total) - Decimal(pend)),
        }
        for eid, nome, qtd, total, pend in linhas
    ]


async def acertar(
    db: AsyncSession,
    loja: Loja,
    *,
    entregador_id: uuid.UUID,
    dia: date,
    usuario_id: uuid.UUID | None,
) -> dict[str, Any]:
    entregador = await obter_entregador(db, loja.id, entregador_id)
    ini, fim = _dia(loja, dia)
    resultado = await db.execute(
        update(Entrega)
        .where(
            Entrega.loja_id == loja.id,
            Entrega.entregador_id == entregador.id,
            Entrega.status == "entregue",
            Entrega.acertada_em.is_(None),
            Entrega.entregue_em >= ini,
            Entrega.entregue_em < fim,
        )
        .values(acertada_em=datetime.now(UTC), acertada_por=usuario_id)
        .returning(Entrega.taxa)
    )
    taxas = [t for (t,) in resultado]
    total = sum(taxas, ZERO)
    if not taxas:
        raise ErroApi("nada_a_acertar", "Não há entregas a acertar neste dia.", 409)
    registrar(
        db,
        loja.id,
        "entrega.acerto",
        ref_tabela="entregador",
        ref_id=entregador.id,
        usuario_id=usuario_id,
        dados={"dia": dia.isoformat(), "entregas": len(taxas), "total": str(total)},
    )
    await publicar(loja.id, "entrega.acerto", entregador_id=str(entregador.id))
    return {
        "entregador_id": str(entregador.id),
        "entregador": entregador.nome,
        "entregas": len(taxas),
        "total": str(total),
    }
