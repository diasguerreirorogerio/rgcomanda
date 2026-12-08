"""Importa todos os modelos para que o Alembic os enxergue."""

from app.models.base import Base
from app.models.loja import Loja

__all__ = ["Base", "Loja"]
