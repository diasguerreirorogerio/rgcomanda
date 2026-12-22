"""Fidelidade com cashback.

O cliente informa o celular (com consentimento) e acumula uma porcentagem do
que consumiu quando a conta fecha. O saldo vira desconto no caixa. Saldo sem
movimento por X dias expira (config da loja).
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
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
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin

TIPOS_MOVIMENTO_FIDELIDADE = ("credito", "resgate", "estorno", "expiracao", "indicacao")


class ClienteFidelidade(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "cliente_fidelidade"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        UniqueConstraint("loja_id", "telefone"),
        UniqueConstraint("loja_id", "codigo_indicacao"),
        ForeignKeyConstraint(
            ["loja_id", "indicado_por_id"],
            ["cliente_fidelidade.loja_id", "cliente_fidelidade.id"],
            ondelete="SET NULL (indicado_por_id)",
        ),
        CheckConstraint("saldo >= 0", name="saldo"),
        CheckConstraint("indicado_por_id IS NULL OR indicado_por_id <> id", name="indicacao"),
    )

    telefone: Mapped[str] = mapped_column(String(13))  # só dígitos, com DDD
    nome: Mapped[str | None] = mapped_column(String(60))
    saldo: Mapped[Decimal] = mapped_column(Numeric(12, 2), server_default="0", default=Decimal("0"))
    consentido_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    ultimo_credito_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Aniversário (opcional, com o mesmo aceite): cupom automático no mês.
    nascimento: Mapped[date | None] = mapped_column(Date)
    # Indique um amigo: código para compartilhar, quem indicou este cliente e
    # quando o bônus do primeiro pedido foi pago a quem indicou.
    codigo_indicacao: Mapped[str | None] = mapped_column(String(8))
    indicado_por_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    indicacao_creditada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MovimentoFidelidade(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "movimento_fidelidade"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loja_id", "cliente_id"],
            ["cliente_fidelidade.loja_id", "cliente_fidelidade.id"],
            ondelete="CASCADE",
        ),
        Index("ix_movimento_fidelidade_loja_id_cliente_id", "loja_id", "cliente_id", "criado_em"),
        # Uma conta credita uma vez só.
        Index(
            "uq_movimento_fidelidade_credito_sessao",
            "sessao_id",
            unique=True,
            postgresql_where=text("tipo = 'credito'"),
        ),
        CheckConstraint(
            "tipo IN ({})".format(", ".join(f"'{t}'" for t in TIPOS_MOVIMENTO_FIDELIDADE)),
            name="tipo",
        ),
    )

    cliente_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tipo: Mapped[str] = mapped_column(String(10))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))  # com sinal
    saldo_apos: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    sessao_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessao.id", ondelete="SET NULL")
    )
    usuario_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )
