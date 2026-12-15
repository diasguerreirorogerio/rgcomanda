"""Importa todos os modelos para que o Alembic os enxergue."""

from app.models.atendimento import (
    Chamado,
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
from app.models.evento import Evento
from app.models.financeiro import CaixaTurno, MovimentoCaixa, Pagamento
from app.models.loja import Loja
from app.models.usuario import RefreshToken, SenhaReset, Usuario

__all__ = [
    "Base",
    "CaixaTurno",
    "Categoria",
    "Chamado",
    "ContadorPedido",
    "Evento",
    "GrupoAdicional",
    "Loja",
    "MovimentoCaixa",
    "OpcaoAdicional",
    "Pagamento",
    "Pedido",
    "PedidoItem",
    "PontoAtendimento",
    "Produto",
    "ProdutoGrupoAdicional",
    "RefreshToken",
    "SenhaReset",
    "Sessao",
    "Sugestao",
    "Usuario",
]
