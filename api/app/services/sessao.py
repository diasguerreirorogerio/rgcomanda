"""Sessões de atendimento: abertura, totais e expiração por inatividade."""

import logging
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import and_, case, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, Pedido, PedidoItem, PontoAtendimento, Sessao
from app.models.atendimento import PREPARAR_EM, STATUS_SESSAO_ATIVA
from app.models.loja import CONFIG_PADRAO
from app.schemas.comum import arredondar
from app.services import horarios

log = logging.getLogger(__name__)

DIAS_RETENCAO_NOME = 30


def config_da_loja(loja: Loja) -> dict:
    return {**CONFIG_PADRAO, **(loja.config or {})}


def loja_aberta(loja: Loja, agora_utc: datetime | None = None) -> bool:
    """Horário de funcionamento, horários extras e dias especiais; vazio = sempre aberta."""
    return horarios.aberta_em(loja, agora_utc or datetime.now(UTC))


async def sessao_ativa_do_ponto(db: AsyncSession, ponto: PontoAtendimento) -> Sessao | None:
    return await db.scalar(
        select(Sessao)
        .where(
            Sessao.loja_id == ponto.loja_id,
            Sessao.ponto_id == ponto.id,
            Sessao.status.in_(STATUS_SESSAO_ATIVA),
        )
        .order_by(Sessao.aberta_em.desc())
        .limit(1)
    )


async def sessao_para_pedido(
    db: AsyncSession, ponto: PontoAtendimento, sessao: Sessao | None = None
) -> Sessao:
    """Mesa: reaproveita a sessão aberta (ou conta pedida) ou cria uma.
    Balcão/totem: cada pedido abre uma sessão nova de pedido único.

    Trava a linha do ponto para que dois celulares na mesma mesa, ao mesmo
    tempo, não criem duas sessões."""
    await db.execute(
        select(PontoAtendimento.id).where(PontoAtendimento.id == ponto.id).with_for_update()
    )
    if sessao is not None:
        # O atendente lança numa sessão escolhida (ex.: um pedido de balcão).
        await db.refresh(sessao)
        if sessao.ponto_id != ponto.id or sessao.status not in STATUS_SESSAO_ATIVA:
            raise ErroApi("sessao_encerrada", "Este atendimento já foi encerrado.", 409)
        return sessao
    if ponto.tipo == "mesa":
        existente = await sessao_ativa_do_ponto(db, ponto)
        if existente is not None:
            return existente
    sessao = Sessao(
        loja_id=ponto.loja_id,
        ponto_id=ponto.id,
        status="aberta",
        token_acesso=secrets.token_urlsafe(24),
    )
    db.add(sessao)
    await db.flush()
    return sessao


def pessoas_da_conta(sessao: Sessao) -> int:
    rodizio = (sessao.rodizio_adultos or 0) + (sessao.rodizio_criancas or 0)
    return sessao.pessoas or (rodizio if sessao.rodizio_id else 0) or 1


async def recalcular_sessao(db: AsyncSession, sessao: Sessao, loja: Loja, tipo_ponto: str) -> None:
    """Subtotal = itens não cancelados de pedidos não cancelados. Rodízio = preço
    por pessoa gravado quando a mesa entrou no rodízio. Taxa de serviço (% da
    config) só em mesa, sobre itens e rodízio, e se o cliente não a recusou.
    Couvert e consumação mínima (por pessoa, config) só em mesa e quando já há
    consumo. Taxa de entrega só em pedido online para entrega, e só enquanto há
    algo a entregar. Total = consumo + taxas + couvert + complemento − descontos
    (mínimo 0)."""
    subtotal = await db.scalar(
        select(func.coalesce(func.sum(PedidoItem.total), 0))
        .join(
            Pedido,
            and_(Pedido.id == PedidoItem.pedido_id, Pedido.loja_id == PedidoItem.loja_id),
        )
        .where(
            Pedido.loja_id == sessao.loja_id,
            Pedido.sessao_id == sessao.id,
            Pedido.status != "cancelado",
            PedidoItem.status == "normal",
        )
    )
    subtotal = arredondar(Decimal(subtotal))
    cfg = config_da_loja(loja)
    mesa = tipo_ponto == "mesa"
    rodizio = (sessao.rodizio_valor or Decimal("0.00")) if sessao.rodizio_id else Decimal("0.00")
    consumo = subtotal + rodizio
    pct = Decimal(str(cfg.get("taxa_servico_pct") or "0"))
    cobra = mesa and sessao.cobrar_taxa is not False
    taxa = arredondar(consumo * pct / 100) if cobra else Decimal("0.00")
    pessoas = pessoas_da_conta(sessao)
    couvert_pessoa = Decimal(str(cfg.get("couvert_valor") or "0"))
    couvert = Decimal("0.00")
    if mesa and consumo > 0 and couvert_pessoa > 0 and sessao.cobrar_couvert is not False:
        couvert = arredondar(couvert_pessoa * pessoas)
    minimo = Decimal(str(cfg.get("consumacao_minima_valor") or "0")) * pessoas
    complemento = Decimal("0.00")
    if mesa and consumo > 0 and minimo > consumo:
        complemento = arredondar(minimo - consumo)
    sessao.subtotal = subtotal
    sessao.taxa_servico = taxa
    sessao.couvert = couvert
    sessao.consumacao_complemento = complemento
    entrega = sessao.taxa_entrega if subtotal > 0 else Decimal("0.00")
    from app.services.promocoes import calcular_desconto

    sessao.cupom_desconto = await calcular_desconto(db, sessao, subtotal)
    sessao.total = max(
        Decimal("0.00"),
        consumo
        + taxa
        + couvert
        + complemento
        + entrega
        - sessao.desconto
        - sessao.cupom_desconto
        - sessao.cashback_usado,
    )


async def expirar_sessoes_inativas(db: AsyncSession, loja: Loja, agora: datetime) -> dict[str, int]:
    """Regra 6.1: sessão parada há X horas (config, padrão 6) é cancelada se
    não tiver pedidos válidos, ou sinalizada ao caixa se tiver valor em aberto.
    Também apaga o nome do cliente 30 dias após o fechamento (LGPD).
    `db` sem RLS (worker) ou restrita à loja; filtra sempre por `loja.id`."""
    horas = int(config_da_loja(loja).get("sessao_inatividade_horas") or 6)
    limite = agora - timedelta(hours=horas)
    parada = and_(
        Sessao.loja_id == loja.id,
        Sessao.status.in_(STATUS_SESSAO_ATIVA),
        Sessao.ultimo_movimento_em < limite,
    )
    tem_pedido_valido = exists().where(
        Pedido.loja_id == Sessao.loja_id,
        Pedido.sessao_id == Sessao.id,
        Pedido.status != "cancelado",
    )

    canceladas = await db.execute(
        update(Sessao)
        .where(parada, ~tem_pedido_valido)
        .values(status="cancelada", fechada_em=agora)
        .execution_options(synchronize_session=False)
    )
    sinalizadas = await db.execute(
        update(Sessao)
        .where(
            parada,
            tem_pedido_valido,
            Sessao.total > Sessao.total_pago,
            Sessao.alerta_inatividade_em.is_(None),
            # Pedido agendado não está parado antes da hora marcada.
            func.coalesce(PREPARAR_EM, limite) <= limite,
        )
        .values(alerta_inatividade_em=agora)
        .execution_options(synchronize_session=False)
    )
    anonimizadas = await db.execute(
        update(Sessao)
        .where(
            Sessao.loja_id == loja.id,
            Sessao.status.in_(("fechada", "cancelada")),
            Sessao.fechada_em < agora - timedelta(days=DIAS_RETENCAO_NOME),
            or_(
                Sessao.nome_cliente.is_not(None),
                Sessao.nota_interna.is_not(None),
                Sessao.entrega.has_key("nome"),
            ),
        )
        # Pedido online: some nome, telefone e endereço; fica só a modalidade e o
        # bairro (relatórios).
        .values(
            nome_cliente=None,
            nota_interna=None,
            entrega=case(
                (
                    Sessao.entrega.is_not(None),
                    func.jsonb_build_object(
                        "modalidade",
                        Sessao.entrega["modalidade"],
                        "bairro",
                        Sessao.entrega["bairro"],
                    ),
                ),
                else_=None,
            ),
        )
        .execution_options(synchronize_session=False)
    )
    # O nome de quem fez cada pedido sai junto.
    await db.execute(
        update(Pedido)
        .where(
            Pedido.loja_id == loja.id,
            Pedido.nome_cliente.is_not(None),
            Pedido.sessao_id.in_(
                select(Sessao.id).where(
                    Sessao.loja_id == loja.id,
                    Sessao.status.in_(("fechada", "cancelada")),
                    Sessao.fechada_em < agora - timedelta(days=DIAS_RETENCAO_NOME),
                )
            ),
        )
        .values(nome_cliente=None)
        .execution_options(synchronize_session=False)
    )
    return {
        "canceladas": canceladas.rowcount,
        "sinalizadas": sinalizadas.rowcount,
        "nomes_apagados": anonimizadas.rowcount,
    }
