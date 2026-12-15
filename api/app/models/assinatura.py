"""Assinatura das lojas: configuração de cobrança da plataforma e faturas."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin


class PlataformaConfig(IdMixin, TimestampMixin, Base):
    """Configurações da plataforma (uma linha por `chave`; hoje só "cobranca")."""

    __tablename__ = "plataforma_config"

    chave: Mapped[str] = mapped_column(String(40), unique=True)
    dados: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class Fatura(IdMixin, LojaMixin, TimestampMixin, Base):
    """Mensalidade de uma loja. Paga por Pix na conta da plataforma."""

    __tablename__ = "fatura"
    __table_args__ = (
        UniqueConstraint("loja_id", "competencia"),
        CheckConstraint("status IN ('aberta', 'paga', 'cancelada')", name="status"),
        Index("ix_fatura_loja_id_status", "loja_id", "status"),
    )

    competencia: Mapped[date] = mapped_column(Date)  # primeiro dia do mês cobrado
    plano: Mapped[str] = mapped_column(String(20))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    vencimento: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="aberta")
    # Cobrança Pix em andamento (a última gerada).
    psp: Mapped[str | None] = mapped_column(String(20))
    txid: Mapped[str | None] = mapped_column(String(35), unique=True)
    copia_cola: Mapped[str | None] = mapped_column(Text)
    qr_base64: Mapped[str | None] = mapped_column(Text)
    pix_expira_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pago_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pago_manual_por: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
