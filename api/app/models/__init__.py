"""Importa todos os modelos para que o Alembic os enxergue."""

from app.models.base import Base
from app.models.cardapio import (
    Categoria,
    GrupoAdicional,
    OpcaoAdicional,
    Produto,
    ProdutoGrupoAdicional,
    Sugestao,
)
from app.models.loja import Loja
from app.models.usuario import RefreshToken, Usuario

__all__ = [
    "Base",
    "Categoria",
    "GrupoAdicional",
    "Loja",
    "OpcaoAdicional",
    "Produto",
    "ProdutoGrupoAdicional",
    "RefreshToken",
    "Sugestao",
    "Usuario",
]
