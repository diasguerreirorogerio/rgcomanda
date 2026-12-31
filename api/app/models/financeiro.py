"""Financeiro: turnos de caixa, sangria/suprimento e pagamentos."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin

METODOS = (
    "pix_online",
    "pix_balcao",
    "dinheiro",
    "credito",
    "debito",
    "voucher",
    "outro",
    "ifood",
    # Cartão pago pelo cliente no checkout do gateway (pedido online).
    "cartao_online",
    # Saldo de um vale-presente da loja.
    "vale_presente",
    # Pago no Rappi, 99Food ou aiqfome.
    "app_delivery",
    # Vendido na conta do cliente; é recebido depois.
    "fiado",
)
STATUS_PAGAMENTO = ("pendente", "pago", "expirado", "estornado", "falhou")
# estorno: dinheiro devolvido da gaveta por um pagamento de turno já fechado.
TIPOS_MOVIMENTO = ("sangria", "suprimento", "estorno")


def _em(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _usuario() -> Mapped[uuid.UUID | None]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL"))


class CaixaTurno(IdMixin, LojaMixin, TimestampMixin, Base):
    """Um turno de caixa: do fundo de troco à contagem no fechamento.
    Cada operador tem no máximo um turno aberto por vez (vários caixas na loja)."""

    __tablename__ = "caixa_turno"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        Index("ix_caixa_turno_loja_id_aberto_em", "loja_id", "aberto_em"),
        Index(
            "uq_caixa_turno_loja_id_aberto_por_aberto",
            "loja_id",
            "aberto_por",
            unique=True,
            postgresql_where=text("status = 'aberto'"),
        ),
        CheckConstraint("status IN ('aberto', 'fechado')", name="status"),
        CheckConstraint("valor_abertura >= 0", name="valor_abertura"),
    )

    aberto_por: Mapped[uuid.UUID | None] = _usuario()
    aberto_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    valor_abertura: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    fechado_por: Mapped[uuid.UUID | None] = _usuario()
    fechado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valor_contado: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Diferença do dinheiro em gaveta: contado − esperado.
    diferenca: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Resumo gravado no fechamento (por método, esperado em dinheiro).
    resumo: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(10), server_default="aberto", default="aberto")


class MovimentoCaixa(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "movimento_caixa"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loja_id", "turno_id"], ["caixa_turno.loja_id", "caixa_turno.id"], ondelete="CASCADE"
        ),
        Index("ix_movimento_caixa_loja_id_turno_id", "loja_id", "turno_id"),
        CheckConstraint(f"tipo IN ({_em(TIPOS_MOVIMENTO)})", name="tipo"),
        CheckConstraint("valor > 0", name="valor"),
    )

    turno_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tipo: Mapped[str] = mapped_column(String(12))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    motivo: Mapped[str] = mapped_column(String(200))
    usuario_id: Mapped[uuid.UUID | None] = _usuario()


class Pagamento(IdMixin, LojaMixin, TimestampMixin, Base):
    """Um pagamento (ou parte) de uma sessão. `valor` é o que abate da conta;
    em dinheiro, `recebido` − `valor` = `troco`."""

    __tablename__ = "pagamento"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loja_id", "sessao_id"], ["sessao.loja_id", "sessao.id"], ondelete="RESTRICT"
        ),
        ForeignKeyConstraint(
            ["loja_id", "turno_id"], ["caixa_turno.loja_id", "caixa_turno.id"], ondelete="RESTRICT"
        ),
        Index("ix_pagamento_loja_id_sessao_id", "loja_id", "sessao_id"),
        Index("ix_pagamento_loja_id_turno_id", "loja_id", "turno_id"),
        Index("ix_pagamento_loja_id_status", "loja_id", "status"),
        ForeignKeyConstraint(
            ["loja_id", "pedido_id"],
            ["pedido.loja_id", "pedido.id"],
            ondelete="SET NULL (pedido_id)",
        ),
        CheckConstraint(f"metodo IN ({_em(METODOS)})", name="metodo"),
        CheckConstraint(f"status IN ({_em(STATUS_PAGAMENTO)})", name="status"),
        CheckConstraint("valor > 0", name="valor"),
        CheckConstraint("troco >= 0", name="troco"),
    )

    sessao_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    # Pagamento antecipado: o Pix libera este pedido para a cozinha.
    pedido_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Nulo para Pix online pago pelo cliente (Fase 8).
    turno_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    metodo: Mapped[str] = mapped_column(String(20))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    recebido: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    troco: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), server_default="0", default=Decimal("0.00")
    )
    status: Mapped[str] = mapped_column(String(10), server_default="pendente", default="pendente")
    # Ex.: "Parte 1 de 3", "Itens: 2× Coxinha".
    descricao: Mapped[str | None] = mapped_column(String(200))
    # Pix (Fase 8).
    psp: Mapped[str | None] = mapped_column(String(30))
    txid: Mapped[str | None] = mapped_column(String(35), unique=True)
    copia_cola: Mapped[str | None] = mapped_column(String(512))
    # Cartão online: página de pagamento do gateway (o cliente paga lá).
    checkout_url: Mapped[str | None] = mapped_column(String(1000))
    qr_base64: Mapped[str | None] = mapped_column(String)
    expira_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pago_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payload_webhook: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    registrado_por: Mapped[uuid.UUID | None] = _usuario()
    estornado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    estornado_por: Mapped[uuid.UUID | None] = _usuario()
    motivo_estorno: Mapped[str | None] = mapped_column(String(200))
