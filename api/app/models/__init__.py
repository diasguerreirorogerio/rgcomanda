"""Importa todos os modelos para que o Alembic os enxergue."""

from app.models.atendimento import (
    ContadorPedido,
    Pedido,
    PedidoItem,
    PontoAtendimento,
    Sessao,
)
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
    "ContadorPedido",
    "GrupoAdicional",
    "Loja",
    "OpcaoAdicional",
    "Pedido",
    "PedidoItem",
    "PontoAtendimento",
    "Produto",
    "ProdutoGrupoAdicional",
    "RefreshToken",
    "Sessao",
    "Sugestao",
    "Usuario",
]
