"""Operação do dia: produto esgotado só por hoje, pausa dos pedidos do cliente,
tempo de preparo estimado e o resumo do dia para o dono."""

import json
import logging
import math
import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import (
    Categoria,
    Chamado,
    FichaTecnica,
    Insumo,
    Loja,
    Pagamento,
    Pedido,
    PedidoItem,
    Produto,
    Sessao,
)
from app.models.atendimento import STATUS_SESSAO_ATIVA
from app.redis import get_redis
from app.schemas.comum import arredondar
from app.services import estoque
from app.services.cardapio import invalidar_cache
from app.services.eventos import publicar, registrar
from app.services.relatorios import _item_vendido
from app.services.sessao import config_da_loja

log = logging.getLogger(__name__)

# "Acabou hoje" volta de madrugada, para quem fecha depois da meia-noite.
HORA_VOLTA = time(5, 0)
MAX_PAUSA_MIN = 240


# --- Esgotado hoje -------------------------------------------------------------------


def proxima_volta(fuso: str, agora_utc: datetime) -> datetime:
    """Próximas 05:00 no fuso da loja, em UTC."""
    agora = agora_utc.astimezone(ZoneInfo(fuso))
    volta = datetime.combine(agora.date(), HORA_VOLTA, ZoneInfo(fuso))
    if volta <= agora:
        volta = datetime.combine(agora.date() + timedelta(days=1), HORA_VOLTA, ZoneInfo(fuso))
    return volta.astimezone(UTC)


async def listar_disponibilidade(db: AsyncSession, loja_id: uuid.UUID) -> list[dict[str, Any]]:
    linhas = await db.execute(
        select(Produto, Categoria.nome)
        .join(
            Categoria,
            and_(Categoria.loja_id == Produto.loja_id, Categoria.id == Produto.categoria_id),
        )
        .where(Produto.loja_id == loja_id, Categoria.ativo.is_(True))
        .order_by(Categoria.ordem, Categoria.nome, Produto.ordem, Produto.nome)
    )
    return [disponibilidade_saida(p, categoria) for p, categoria in linhas]


def disponibilidade_saida(p: Produto, categoria: str | None = None) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "nome": p.nome,
        "categoria": categoria,
        "setor_preparo": p.setor_preparo,
        "disponivel": p.disponivel,
        "volta_em": p.volta_em.isoformat() if p.volta_em else None,
        # Acabou um insumo da ficha técnica: volta quando repuser o estoque.
        "por_estoque": p.esgotado_auto,
    }


async def definir_disponibilidade(
    db: AsyncSession,
    loja: Loja,
    produto_id: uuid.UUID,
    *,
    disponivel: bool,
    so_hoje: bool,
    usuario_id: uuid.UUID,
    agora_utc: datetime | None = None,
) -> Produto:
    produto = await db.scalar(
        select(Produto)
        .where(Produto.loja_id == loja.id, Produto.id == produto_id)
        .with_for_update()
    )
    if produto is None:
        raise ErroApi("nao_encontrado", "Produto não encontrado.", 404)
    produto.disponivel = disponivel
    produto.esgotado_auto = False  # escolha da equipe vale sobre o automático
    produto.volta_em = (
        proxima_volta(loja.fuso, agora_utc or datetime.now(UTC))
        if so_hoje and not disponivel
        else None
    )
    registrar(
        db,
        loja.id,
        "produto.disponivel" if disponivel else "produto.esgotado",
        ref_tabela="produto",
        ref_id=produto.id,
        usuario_id=usuario_id,
        dados={"nome": produto.nome, **({} if disponivel else {"so_hoje": so_hoje})},
    )
    await db.commit()
    await invalidar_cache(loja.id)
    await publicar(loja.id, "cardapio.disponibilidade", produto_id=produto.id)
    return produto


async def reabrir_produtos(db: AsyncSession, loja: Loja) -> int:
    """Worker: devolve ao cardápio o que estava esgotado só por hoje. Se faltar
    insumo na ficha técnica, continua esgotado até repor o estoque."""
    produtos = list(
        await db.scalars(
            select(Produto)
            .where(
                Produto.loja_id == loja.id,
                Produto.volta_em.is_not(None),
                Produto.volta_em <= datetime.now(UTC),
            )
            .with_for_update(skip_locked=True)
        )
    )
    if not produtos:
        return 0
    for p in produtos:
        p.disponivel, p.volta_em = True, None
        registrar(
            db,
            loja.id,
            "produto.disponivel",
            ref_tabela="produto",
            ref_id=p.id,
            dados={"nome": p.nome},
        )
    await db.flush()
    insumos = set(
        await db.scalars(
            select(FichaTecnica.insumo_id).where(
                FichaTecnica.loja_id == loja.id,
                FichaTecnica.produto_id.in_([p.id for p in produtos]),
            )
        )
    )
    await estoque.atualizar_disponibilidade(db, loja.id, insumos)
    await db.commit()
    await invalidar_cache(loja.id)
    await publicar(loja.id, "cardapio.disponibilidade")
    return len(produtos)


async def aplicar_precos_agendados(
    db: AsyncSession, loja: Loja, agora_utc: datetime | None = None
) -> int:
    """Worker: o preço marcado passa a valer no começo do dia escolhido."""
    hoje = (agora_utc or datetime.now(UTC)).astimezone(ZoneInfo(loja.fuso)).date()
    produtos = list(
        await db.scalars(
            select(Produto)
            .where(Produto.loja_id == loja.id, Produto.preco_agendado_em <= hoje)
            .with_for_update(skip_locked=True)
        )
    )
    if not produtos:
        return 0
    for p in produtos:
        antes, p.preco = p.preco, p.preco_agendado
        p.preco_agendado = p.preco_agendado_em = None
        if p.preco != antes:
            registrar(
                db,
                loja.id,
                "produto.preco",
                ref_tabela="produto",
                ref_id=p.id,
                dados={"nome": p.nome, "de": str(antes), "para": str(p.preco), "agendado": True},
            )
    await db.commit()
    await invalidar_cache(loja.id)
    await publicar(loja.id, "cardapio.disponibilidade")
    return len(produtos)


# --- Pausa dos pedidos do cliente ------------------------------------------------------


def pausa_ate(loja: Loja, agora_utc: datetime | None = None) -> datetime | None:
    """Fim da pausa em andamento (QR e pedido online), ou None."""
    texto = ((loja.config or {}).get("pausa") or {}).get("ate")
    if not texto:
        return None
    ate = datetime.fromisoformat(texto)
    return ate if ate > (agora_utc or datetime.now(UTC)) else None


async def definir_pausa(
    db: AsyncSession, loja_id: uuid.UUID, minutos: int, usuario_id: uuid.UUID
) -> datetime | None:
    """`minutos=0` retoma os pedidos na hora."""
    loja = await db.scalar(select(Loja).where(Loja.id == loja_id).with_for_update())
    ate = datetime.now(UTC) + timedelta(minutes=minutos) if minutos else None
    loja.config = {**(loja.config or {}), "pausa": {"ate": ate.isoformat() if ate else None}}
    registrar(
        db,
        loja_id,
        "loja.pausada" if ate else "loja.retomada",
        ref_tabela="loja",
        ref_id=loja_id,
        usuario_id=usuario_id,
        dados={"minutos": minutos} if ate else {},
    )
    await db.commit()
    await publicar(loja_id, "loja.pausa", ate=ate.isoformat() if ate else None)
    return ate


# --- Recado para a equipe ------------------------------------------------------------------


def recado(loja: Loja) -> dict[str, Any] | None:
    """Recado em vigor (vale até o fim do dia `ate`, no fuso da loja)."""
    r = (loja.config or {}).get("recado") or {}
    if not r.get("texto"):
        return None
    hoje = datetime.now(ZoneInfo(loja.fuso)).date().isoformat()
    return r if r["ate"] >= hoje else None


async def definir_recado(
    db: AsyncSession, loja_id: uuid.UUID, texto: str, dias: int, usuario_id: uuid.UUID, nome: str
) -> dict[str, Any] | None:
    """Texto vazio tira o recado. `dias=1` vale só hoje."""
    loja = await db.scalar(
        select(Loja)
        .where(Loja.id == loja_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    novo: dict[str, Any] = {}
    if texto:
        hoje = datetime.now(ZoneInfo(loja.fuso)).date()
        novo = {
            "id": str(uuid.uuid4()),
            "texto": texto,
            "ate": (hoje + timedelta(days=dias - 1)).isoformat(),
            "por": nome,
            "em": datetime.now(UTC).isoformat(),
        }
    loja.config = {**(loja.config or {}), "recado": novo}
    registrar(
        db,
        loja_id,
        "loja.recado",
        ref_tabela="loja",
        ref_id=loja_id,
        usuario_id=usuario_id,
        dados={"recado": texto or "(retirado)"},
    )
    await db.commit()
    return recado(loja)


# --- Tempo de preparo estimado -----------------------------------------------------------

AMOSTRA_MINIMA = 5
TEMPO_MAXIMO_MIN = 90


async def tempo_preparo(db: AsyncSession, loja: Loja) -> int | None:
    """Mediana do preparo dos últimos pedidos, arredondada para cima de 5 em 5 min.

    Usa as últimas 3 horas (refletem o movimento de agora); com poucos pedidos,
    os últimos 14 dias. Sem amostra, ou acima de 90 min (a cozinha não está
    marcando "pronto" na hora), não promete nada ao cliente."""
    if not config_da_loja(loja).get("mostrar_tempo_preparo"):
        return None
    chave = f"rgcomanda:tempo_preparo:{loja.id}"
    try:
        if em_cache := await get_redis().get(chave):
            return json.loads(em_cache)
    except Exception:  # noqa: BLE001 - sem cache, calcula
        log.warning("tempo_preparo_cache_falhou", extra={"loja_id": str(loja.id)})
    minutos = await _calcular_tempo(db, loja.id)
    try:
        await get_redis().set(chave, json.dumps(minutos), ex=60)
    except Exception:  # noqa: BLE001
        log.warning("tempo_preparo_cache_falhou", extra={"loja_id": str(loja.id)})
    return minutos


async def _calcular_tempo(db: AsyncSession, loja_id: uuid.UUID) -> int | None:
    agora = datetime.now(UTC)
    inicio = func.coalesce(Pedido.confirmado_em, Pedido.criado_em)
    foi_a_cozinha = exists().where(
        PedidoItem.loja_id == Pedido.loja_id,
        PedidoItem.pedido_id == Pedido.id,
        PedidoItem.setor_preparo != "nenhum",
    )
    for janela in (timedelta(hours=3), timedelta(days=14)):
        ultimos = (
            select(extract("epoch", Pedido.pronto_em - inicio).label("s"))
            .where(
                Pedido.loja_id == loja_id,
                Pedido.status != "cancelado",
                Pedido.origem.in_(("qr", "atendente", "balcao")),
                Pedido.pronto_em >= agora - janela,
                foi_a_cozinha,
            )
            .order_by(Pedido.pronto_em.desc())
            .limit(30)
            .subquery()
        )
        n, mediana = (
            await db.execute(
                select(func.count(), func.percentile_cont(0.5).within_group(ultimos.c.s))
            )
        ).one()
        if n >= AMOSTRA_MINIMA:
            minutos = max(5, math.ceil(float(mediana) / 300) * 5)
            return minutos if minutos <= TEMPO_MAXIMO_MIN else None
    return None


# --- Resumo do dia -----------------------------------------------------------------------


async def _vendas(
    db: AsyncSession, loja_id: uuid.UUID, de: datetime, ate: datetime
) -> tuple[int, Decimal]:
    n, total = (
        await db.execute(
            select(
                func.count(func.distinct(Pedido.id)), func.coalesce(func.sum(PedidoItem.total), 0)
            )
            .join(PedidoItem, _item_vendido())
            .where(
                Pedido.loja_id == loja_id,
                Pedido.status != "cancelado",
                Pedido.criado_em >= de,
                Pedido.criado_em < ate,
            )
        )
    ).one()
    return n, arredondar(Decimal(total))


def _inicio_do_dia(dia: date, fuso: ZoneInfo) -> datetime:
    return datetime.combine(dia, time.min, fuso).astimezone(UTC)


async def resumo_do_dia(
    db: AsyncSession, loja: Loja, agora_utc: datetime | None = None
) -> dict[str, Any]:
    agora = agora_utc or datetime.now(UTC)
    fuso = ZoneInfo(loja.fuso)
    local = agora.astimezone(fuso)
    cfg = config_da_loja(loja)
    inicio = _inicio_do_dia(local.date(), fuso)
    # Mesmo dia da semana passada, até esta mesma hora: comparação justa.
    antes = local.date() - timedelta(days=7)
    antes_ate = datetime.combine(antes, local.time(), fuso).astimezone(UTC)

    pedidos, total = await _vendas(db, loja.id, inicio, agora)
    pedidos_antes, total_antes = await _vendas(db, loja.id, _inicio_do_dia(antes, fuso), antes_ate)
    recebido = await db.scalar(
        select(func.coalesce(func.sum(Pagamento.valor), 0)).where(
            Pagamento.loja_id == loja.id, Pagamento.status == "pago", Pagamento.pago_em >= inicio
        )
    )
    contas, em_aberto = (
        await db.execute(
            select(
                func.count(), func.coalesce(func.sum(Sessao.total - Sessao.total_pago), 0)
            ).where(
                Sessao.loja_id == loja.id,
                Sessao.status.in_(STATUS_SESSAO_ATIVA),
                Sessao.total > 0,
            )
        )
    ).one()
    atraso = timedelta(minutes=int(cfg.get("cozinha_alerta_vermelho_min") or 20))
    na_cozinha, atrasados = (
        await db.execute(
            select(func.count(), func.count().filter(Pedido.criado_em <= agora - atraso)).where(
                Pedido.loja_id == loja.id, Pedido.status.in_(("recebido", "em_preparo"))
            )
        )
    ).one()

    async def contar(modelo: Any, *filtros: Any) -> int:
        return await db.scalar(
            select(func.count()).select_from(modelo).where(modelo.loja_id == loja.id, *filtros)
        )

    meta = arredondar(Decimal(str(cfg.get("meta_dia") or "0")))
    ate = pausa_ate(loja, agora)
    return {
        "vendas": str(total),
        "pedidos": pedidos,
        "ticket_pedido": str(arredondar(total / pedidos)) if pedidos else "0.00",
        "recebido": str(arredondar(Decimal(recebido))),
        "semana_passada": {
            "vendas": str(total_antes),
            "pedidos": pedidos_antes,
            "variacao_pct": (
                int(((total - total_antes) * 100 / total_antes).to_integral_value())
                if total_antes
                else None
            ),
        },
        "meta": str(meta),
        "meta_pct": int(total * 100 / meta) if meta else None,
        "contas_abertas": contas,
        "valor_em_aberto": str(arredondar(Decimal(em_aberto))),
        "na_cozinha": na_cozinha,
        "atrasados": atrasados,
        "chamados": await contar(Chamado, Chamado.status == "aberto"),
        "esgotados": await contar(Produto, Produto.disponivel.is_(False)),
        "estoque_baixo": await contar(
            Insumo,
            Insumo.ativo.is_(True),
            Insumo.estoque_minimo > 0,
            Insumo.saldo <= Insumo.estoque_minimo,
        ),
        "pausada_ate": ate.isoformat() if ate else None,
    }
