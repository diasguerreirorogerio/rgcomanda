"""Impressão térmica direta: impressoras (agentes locais) e o que já imprimiram.

Um programa pequeno no computador da loja (agente) se identifica com o token
da impressora, busca os pedidos novos dos setores dela e confirma o que
imprimiu. O token fica guardado só como hash.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin


class Impressora(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "impressora"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        UniqueConstraint("token_hash"),
    )

    nome: Mapped[str] = mapped_column(String(60))
    # Setores que esta impressora recebe; vazio = todos.
    setores: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    colunas: Mapped[int] = mapped_column(Integer, server_default="48", default=48)
    token_hash: Mapped[str] = mapped_column(String(64))
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    ultimo_contato_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    agente: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # versão, sistema


class ImpressaoFeita(IdMixin, LojaMixin, Base):
    __tablename__ = "impressao_feita"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loja_id", "impressora_id"],
            ["impressora.loja_id", "impressora.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["loja_id", "pedido_id"], ["pedido.loja_id", "pedido.id"], ondelete="CASCADE"
        ),
        UniqueConstraint("impressora_id", "pedido_id"),
        Index("ix_impressao_feita_loja_id_pedido_id", "loja_id", "pedido_id"),
    )

    impressora_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    pedido_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    impresso_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
