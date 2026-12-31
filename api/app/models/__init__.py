"""Importa todos os modelos para que o Alembic os enxergue."""

from app.models.assinatura import Fatura, PlataformaConfig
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
from app.models.checklist import ChecklistMarca
from app.models.estoque import FichaTecnica, Insumo, MovimentoEstoque
from app.models.evento import Evento
from app.models.extras import (
    ItemFornecedor,
    NotaCompra,
    PontoRegistro,
    RepasseRecebido,
    Rodizio,
)
from app.models.fiado import ClienteFiado, MovimentoFiado
from app.models.fidelidade import ClienteFidelidade, MovimentoFidelidade
from app.models.financeiro import CaixaTurno, MovimentoCaixa, Pagamento
from app.models.gestao import ContaPagar, Entrega, Entregador, Fornecedor, Reserva
from app.models.impressao import ImpressaoFeita, Impressora
from app.models.loja import Loja
from app.models.melhorias import (
    Avaliacao,
    ComboItem,
    Cupom,
    DocumentoFiscal,
    MensagemWhatsapp,
    PedidoIfood,
    Promocao,
    TransacaoTef,
)
from app.models.novidades import (
    Etiqueta,
    FilaEspera,
    LoteInsumo,
    MovimentoVale,
    PedidoApp,
    ValePresente,
)
from app.models.rede import Rede
from app.models.usuario import RefreshToken, SenhaReset, Usuario

__all__ = [
    "ChecklistMarca",
    "ItemFornecedor",
    "NotaCompra",
    "PontoRegistro",
    "RepasseRecebido",
    "Rodizio",
    "Etiqueta",
    "FilaEspera",
    "LoteInsumo",
    "ClienteFiado",
    "MovimentoFiado",
    "MovimentoVale",
    "PedidoApp",
    "ValePresente",
    "ContaPagar",
    "Entrega",
    "Entregador",
    "Fornecedor",
    "Reserva",
    "Avaliacao",
    "ComboItem",
    "Cupom",
    "DocumentoFiscal",
    "MensagemWhatsapp",
    "PedidoIfood",
    "Promocao",
    "Rede",
    "TransacaoTef",
    "Base",
    "CaixaTurno",
    "Categoria",
    "Chamado",
    "ClienteFidelidade",
    "ContadorPedido",
    "Evento",
    "FichaTecnica",
    "Insumo",
    "MovimentoEstoque",
    "Fatura",
    "GrupoAdicional",
    "ImpressaoFeita",
    "Impressora",
    "Loja",
    "MovimentoCaixa",
    "MovimentoFidelidade",
    "OpcaoAdicional",
    "Pagamento",
    "Pedido",
    "PlataformaConfig",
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
