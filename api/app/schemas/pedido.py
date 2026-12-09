import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

Quantidade = Annotated[Decimal, Field(gt=0, le=999, max_digits=7, decimal_places=3)]


class ItemEntrada(BaseModel):
    """O cliente manda só ids, quantidade e observação. Preço vem do servidor."""

    model_config = ConfigDict(extra="ignore")  # "preco" enviado pelo navegador é ignorado

    produto_id: uuid.UUID
    quantidade: Quantidade = Decimal("1")
    opcoes: list[uuid.UUID] = Field(default_factory=list, max_length=50)
    observacao: str | None = Field(default=None, max_length=200)

    @field_validator("observacao")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class PedidoEntrada(BaseModel):
    model_config = ConfigDict(extra="ignore")

    itens: list[ItemEntrada] = Field(min_length=1, max_length=50)
    observacao: str | None = Field(default=None, max_length=300)
    nome_cliente: str | None = Field(default=None, max_length=60)

    @field_validator("observacao", "nome_cliente")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class AdicionalSaida(BaseModel):
    grupo: str
    nome: str
    preco_extra: Decimal


class ItemSaida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    produto_id: uuid.UUID | None
    nome: str
    quantidade: Decimal
    unidade: str
    preco_unitario: Decimal
    adicionais: list[AdicionalSaida]
    total: Decimal
    observacao: str | None
    setor_preparo: str
    status: str
    motivo_cancelamento: str | None = None


class PedidoSaida(BaseModel):
    id: uuid.UUID
    numero: int
    status: str
    origem: str
    total: Decimal
    observacao: str | None
    criado_em: datetime
    itens: list[ItemSaida]


class SessaoSaida(BaseModel):
    id: uuid.UUID
    status: str
    nome_cliente: str | None
    subtotal: Decimal
    taxa_servico: Decimal
    desconto: Decimal
    total: Decimal
    total_pago: Decimal
    cobrar_taxa: bool = True
    pedidos: list[PedidoSaida] = []
    # Chamados em aberto nesta sessão: "garcom", "conta".
    chamados: list[str] = []


class PedidoCriado(BaseModel):
    pedido: PedidoSaida
    sessao: SessaoSaida
    # Balcão/totem: segredo para acompanhar a própria sessão (header X-Sessao).
    sessao_token: str | None = None


def item_saida(item: Any) -> ItemSaida:
    return ItemSaida(
        id=item.id,
        produto_id=item.produto_id,
        nome=item.nome_snapshot,
        quantidade=item.quantidade,
        unidade=item.unidade,
        preco_unitario=item.preco_unitario_snapshot,
        adicionais=[AdicionalSaida(**a) for a in item.adicionais_snapshot],
        total=item.total,
        observacao=item.observacao,
        setor_preparo=item.setor_preparo,
        status=item.status,
        motivo_cancelamento=item.motivo_cancelamento,
    )
