"""Log append-only de eventos (auditoria, tempo real e relatórios)."""

import uuid
from typing import Any

from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin


class Evento(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "evento"
    __table_args__ = (
        Index("ix_evento_loja_id_criado_em", "loja_id", "criado_em"),
        Index("ix_evento_loja_id_ref_id", "loja_id", "ref_id"),
    )

    tipo: Mapped[str] = mapped_column(String(40))
    ref_tabela: Mapped[str | None] = mapped_column(String(40))
    ref_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    usuario_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )
    dados: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
