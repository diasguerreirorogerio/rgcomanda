"""Fiado: clientes que compram na conta e pagam depois."""

import uuid
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin
from app.models.novidades import _em, _fk, _usuario

TIPOS_MOVIMENTO_FIADO = ("compra", "estorno", "recebimento", "ajuste")


class ClienteFiado(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "cliente_fiado"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        CheckConstraint("saldo >= 0", name="saldo"),
        CheckConstraint("limite IS NULL OR limite >= 0", name="limite"),
    )

    nome: Mapped[str] = mapped_column(String(80))
    telefone: Mapped[str | None] = mapped_column(String(13))  # só dígitos, com DDD
    observacao: Mapped[str | None] = mapped_column(String(200))
    # Quanto pode dever ao todo; nulo = sem limite.
    limite: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Quanto deve hoje.
    saldo: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), server_default="0", default=Decimal("0.00")
    )
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    # Dados pessoais apagados a pedido; os lançamentos ficam para o caixa.
    excluido: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)


class MovimentoFiado(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "movimento_fiado"
    __table_args__ = (
        _fk(["cliente_id"], "cliente_fiado"),
        _fk(["turno_id"], "caixa_turno", ondelete="RESTRICT"),
        ForeignKeyConstraint(["pagamento_id"], ["pagamento.id"], ondelete="SET NULL"),
        Index(
            "ix_movimento_fiado_loja_id_cliente_id_criado_em", "loja_id", "cliente_id", "criado_em"
        ),
        Index("ix_movimento_fiado_loja_id_turno_id", "loja_id", "turno_id"),
        Index("ix_movimento_fiado_pagamento_id", "pagamento_id"),
        CheckConstraint(f"tipo IN ({_em(TIPOS_MOVIMENTO_FIADO)})", name="tipo"),
        CheckConstraint("valor <> 0", name="valor"),
    )

    cliente_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tipo: Mapped[str] = mapped_column(String(12))
    # Com sinal: compra aumenta a dívida; recebimento e estorno diminuem.
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    saldo_apos: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # Recebimento: como o cliente pagou e em qual turno.
    metodo: Mapped[str | None] = mapped_column(String(20))
    turno_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    pagamento_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    motivo: Mapped[str | None] = mapped_column(String(200))
    usuario_id: Mapped[uuid.UUID | None] = _usuario()
