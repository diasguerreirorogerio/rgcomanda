import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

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


class EntregaEntrada(BaseModel):
    """Pedido online: retirar no balcão ou receber em casa."""

    modalidade: Literal["retirada", "entrega"]
    nome: str = Field(min_length=2, max_length=60)
    telefone: str = Field(min_length=8, max_length=20)
    endereco: str | None = Field(default=None, max_length=160)
    complemento: str | None = Field(default=None, max_length=80)
    bairro: str | None = Field(default=None, max_length=60)
    referencia: str | None = Field(default=None, max_length=120)
    # Vazio = o quanto antes. Só vale um horário de `GET .../agendamento`.
    agendado_para: AwareDatetime | None = None
    # Só quando a loja recebe na retirada/entrega.
    pagar_com: Literal["dinheiro", "cartao", "pix"] | None = None
    # Dinheiro: nota que o cliente vai dar (vazio = não precisa de troco).
    troco_para: Decimal | None = Field(
        default=None, gt=0, le=Decimal("9999.99"), max_digits=6, decimal_places=2
    )

    @field_validator("nome", "endereco", "complemento", "bairro", "referencia")
    @classmethod
    def _texto(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    @field_validator("telefone")
    @classmethod
    def _telefone(cls, v: str) -> str:
        digitos = re.sub(r"\D", "", v)
        if not 10 <= len(digitos) <= 13:
            raise ValueError("informe o telefone com DDD")
        return digitos


class PedidoEntrada(BaseModel):
    model_config = ConfigDict(extra="ignore")

    itens: list[ItemEntrada] = Field(min_length=1, max_length=50)
    observacao: str | None = Field(default=None, max_length=300)
    nome_cliente: str | None = Field(default=None, max_length=60)
    entrega: EntregaEntrada | None = None
    cupom: str | None = Field(default=None, max_length=30)

    @field_validator("observacao", "nome_cliente", "cupom")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        return (v or "").strip() or None


class AdicionalSaida(BaseModel):
    grupo: str
    nome: str
    preco_extra: Decimal
    # Para "pedir de novo" (pedidos de apps de fora não têm).
    opcao_id: uuid.UUID | None = None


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
    preco_original: Decimal | None = None
    promocao: str | None = None
    componentes: list[dict[str, Any]] = []
    # Incluso no rodízio da mesa (sai a R$ 0).
    rodizio: bool = False
    # Cortesia da casa: sai a R$ 0. O motivo é interno, não vai para o cliente.
    cortesia: bool = False


class PedidoSaida(BaseModel):
    id: uuid.UUID
    numero: int
    status: str
    origem: str
    total: Decimal
    observacao: str | None
    nome_cliente: str | None = None
    urgente: bool = False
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
    taxa_entrega: Decimal = Decimal("0.00")
    # Couvert artístico (por pessoa) e o complemento da consumação mínima.
    couvert: Decimal = Decimal("0.00")
    cobrar_couvert: bool = True
    consumacao_complemento: Decimal = Decimal("0.00")
    # Rodízio da mesa: {id, nome, adultos, criancas, valor, categorias}.
    rodizio: dict[str, Any] | None = None
    entrega: dict[str, Any] | None = None
    cashback_usado: Decimal = Decimal("0.00")
    cupom_codigo: str | None = None
    cupom_desconto: Decimal = Decimal("0.00")
    # Fidelidade: cliente da conta (celular mascarado), saldo e cashback previsto.
    fidelidade: dict[str, Any] | None = None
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
        preco_original=item.preco_original,
        promocao=item.promocao,
        componentes=item.componentes or [],
        rodizio=bool(getattr(item, "rodizio", False)),
        cortesia=item.cortesia_valor is not None,
    )
