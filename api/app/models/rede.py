"""Rede de lojas (filiais de um mesmo dono). Tabela da plataforma, sem RLS."""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin


class Rede(IdMixin, TimestampMixin, Base):
    __tablename__ = "rede"

    nome: Mapped[str] = mapped_column(String(120))
