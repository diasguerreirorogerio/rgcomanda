"""Marcas do checklist da equipe. A lista de tarefas fica em
`loja.config["checklist"]`; aqui só o que foi feito em cada dia."""

import uuid
from datetime import date

from sqlalchemy import Date, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin


class ChecklistMarca(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "checklist_marca"
    __table_args__ = (UniqueConstraint("loja_id", "dia", "item_id"),)

    dia: Mapped[date] = mapped_column(Date)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    usuario_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )
