"""Atendimento: pontos (mesa/balcão/totem), sessões, pedidos e itens."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    UniqueConstraint,
    cast,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin

TIPOS_PONTO = ("mesa", "balcao", "totem", "online", "ifood", "delivery")
STATUS_SESSAO = ("aberta", "conta_solicitada", "fechada", "cancelada")
STATUS_SESSAO_ATIVA = ("aberta", "conta_solicitada")
STATUS_PEDIDO = (
    "aguardando_pagamento",
    "aguardando_confirmacao",
    "recebido",
    "em_preparo",
    "pronto",
    "entregue",
    "cancelado",
)
ORIGENS = ("qr", "atendente", "balcao", "online", "ifood", "rappi", "99food", "aiqfome")


def _em(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _dinheiro() -> Mapped[Decimal]:
    return mapped_column(Numeric(12, 2), server_default="0", default=Decimal("0.00"))


class PontoAtendimento(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "ponto_atendimento"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        UniqueConstraint("loja_id", "identificador"),
        CheckConstraint(f"tipo IN ({_em(TIPOS_PONTO)})", name="tipo"),
        CheckConstraint("length(qr_token) >= 22", name="qr_token"),
    )

    tipo: Mapped[str] = mapped_column(String(10), server_default="mesa", default="mesa")
    identificador: Mapped[str] = mapped_column(String(40))
    # Único em toda a plataforma: é ele que leva o cliente à loja certa.
    qr_token: Mapped[str] = mapped_column(String(64), unique=True)
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    # Parte da casa: "Salão", "Varanda". O atendente filtra as mesas por ele.
    ambiente: Mapped[str | None] = mapped_column(String(40))
    # Quantas pessoas cabem (vazio: não informado).
    lugares: Mapped[int | None] = mapped_column(Integer)


class Sessao(IdMixin, LojaMixin, TimestampMixin, Base):
    """Uma ocupação da mesa (ou um pedido único de balcão/totem)."""

    __tablename__ = "sessao"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        ForeignKeyConstraint(
            ["loja_id", "ponto_id"],
            ["ponto_atendimento.loja_id", "ponto_atendimento.id"],
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["loja_id", "cupom_id"],
            ["cupom.loja_id", "cupom.id"],
            ondelete="SET NULL (cupom_id)",
        ),
        ForeignKeyConstraint(
            ["loja_id", "cliente_fidelidade_id"],
            ["cliente_fidelidade.loja_id", "cliente_fidelidade.id"],
            ondelete="SET NULL (cliente_fidelidade_id)",
        ),
        Index("ix_sessao_loja_id_ponto_id_status", "loja_id", "ponto_id", "status"),
        Index(
            "ix_sessao_loja_id_status_ultimo_movimento_em",
            "loja_id",
            "status",
            "ultimo_movimento_em",
        ),
        CheckConstraint(f"status IN ({_em(STATUS_SESSAO)})", name="status"),
        CheckConstraint("pessoas IS NULL OR pessoas BETWEEN 1 AND 99", name="pessoas"),
        ForeignKeyConstraint(
            ["loja_id", "rodizio_id"],
            ["rodizio.loja_id", "rodizio.id"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "rodizio_id IS NULL OR rodizio_adultos + rodizio_criancas BETWEEN 1 AND 99",
            name="rodizio_pessoas",
        ),
    )

    ponto_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String(20), server_default="aberta", default="aberta")
    # Segredo do dispositivo que abriu a sessão de balcão/totem (acompanhamento).
    token_acesso: Mapped[str] = mapped_column(String(64), unique=True)
    aberta_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    fechada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ultimo_movimento_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    alerta_inatividade_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    nome_cliente: Mapped[str | None] = mapped_column(String(60))
    pessoas: Mapped[int | None] = mapped_column(Integer)
    # Recado da equipe sobre a mesa; nunca vai para o cliente.
    nota_interna: Mapped[str | None] = mapped_column(String(200))
    subtotal: Mapped[Decimal] = _dinheiro()
    taxa_servico: Mapped[Decimal] = _dinheiro()
    desconto: Mapped[Decimal] = _dinheiro()
    total: Mapped[Decimal] = _dinheiro()
    total_pago: Mapped[Decimal] = _dinheiro()
    # Pedido online: taxa de entrega (da tabela de bairros) e dados de contato
    # e endereço ({modalidade, nome, telefone, endereco, bairro, ...}).
    taxa_entrega: Mapped[Decimal] = _dinheiro()
    entrega: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Fidelidade: cliente identificado pelo celular e cashback usado nesta conta.
    cliente_fidelidade_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cashback_usado: Mapped[Decimal] = _dinheiro()
    # Cupom de desconto (valor recalculado com a conta).
    cupom_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cupom_codigo: Mapped[str | None] = mapped_column(String(30))
    cupom_desconto: Mapped[Decimal] = _dinheiro()
    # O cliente pode recusar a taxa de serviço no caixa.
    cobrar_taxa: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    fechada_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )
    # Garçom que atendeu a mesa: a taxa de serviço da conta vai para ele no acerto.
    garcom_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )
    # Couvert artístico por pessoa (config da loja); o caixa pode tirar.
    couvert: Mapped[Decimal] = _dinheiro()
    cobrar_couvert: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    # Consumação mínima: o que falta para chegar ao mínimo por pessoa.
    consumacao_complemento: Mapped[Decimal] = _dinheiro()
    # Rodízio: preço por pessoa; itens das categorias incluídas saem a R$ 0.
    rodizio_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    rodizio_adultos: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    rodizio_criancas: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    rodizio_valor: Mapped[Decimal] = _dinheiro()


class ContadorPedido(Base):
    """Último número de pedido emitido por loja e dia (no fuso da loja)."""

    __tablename__ = "contador_pedido"
    __table_args__ = (PrimaryKeyConstraint("loja_id", "data_ref"),)

    loja_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("loja.id", ondelete="CASCADE")
    )
    data_ref: Mapped[date] = mapped_column(Date)
    ultimo: Mapped[int] = mapped_column(Integer)


# Coluna calculada: quando um pedido agendado entra na fila (NULL = pedido normal).
PREPARAR_EM = cast(Sessao.entrega["preparar_em"].astext, DateTime(timezone=True))


class Pedido(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "pedido"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        ForeignKeyConstraint(
            ["loja_id", "sessao_id"], ["sessao.loja_id", "sessao.id"], ondelete="RESTRICT"
        ),
        UniqueConstraint("loja_id", "idempotency_key"),
        UniqueConstraint("loja_id", "data_ref", "numero"),
        Index("ix_pedido_loja_id_status_criado_em", "loja_id", "status", "criado_em"),
        Index("ix_pedido_loja_id_sessao_id", "loja_id", "sessao_id"),
        CheckConstraint(f"status IN ({_em(STATUS_PEDIDO)})", name="status"),
        CheckConstraint(f"origem IN ({_em(ORIGENS)})", name="origem"),
        CheckConstraint("total >= 0", name="total"),
    )

    sessao_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    data_ref: Mapped[date] = mapped_column(Date)
    numero: Mapped[int] = mapped_column(Integer)
    origem: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(24))
    observacao: Mapped[str | None] = mapped_column(String(300))
    # Quem pediu, para separar a conta (apagado com o nome da conta, em 30 dias).
    nome_cliente: Mapped[str | None] = mapped_column(String(60))
    # O salão pediu pressa: vai para o topo da cozinha.
    urgente: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    total: Mapped[Decimal] = _dinheiro()
    idempotency_key: Mapped[str] = mapped_column(String(100))
    criado_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )
    dispositivo_hash: Mapped[str | None] = mapped_column(String(64))
    confirmado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Marcos de tempo (tempo de preparo nos relatórios).
    preparo_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pronto_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    entregue_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PedidoItem(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "pedido_item"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loja_id", "pedido_id"], ["pedido.loja_id", "pedido.id"], ondelete="CASCADE"
        ),
        # Excluir o produto do cardápio não apaga o histórico: só desliga a referência
        # (os snapshots guardam nome e preço).
        ForeignKeyConstraint(
            ["loja_id", "produto_id"],
            ["produto.loja_id", "produto.id"],
            ondelete="SET NULL (produto_id)",
        ),
        Index("ix_pedido_item_loja_id_pedido_id", "loja_id", "pedido_id"),
        CheckConstraint("quantidade > 0", name="quantidade"),
        CheckConstraint("status IN ('normal', 'cancelado')", name="status"),
    )

    pedido_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    produto_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    nome_snapshot: Mapped[str] = mapped_column(String(120))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(12, 3))
    unidade: Mapped[str] = mapped_column(String(2), server_default="un", default="un")
    preco_unitario_snapshot: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # [{"grupo": "Extras", "opcao_id": "...", "nome": "Bacon", "preco_extra": "4.00"}]
    adicionais_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    total: Mapped[Decimal] = _dinheiro()
    # Promoção: preço de tabela e nome da promoção aplicada.
    preco_original: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    promocao: Mapped[str | None] = mapped_column(String(80))
    # Combo: [{"nome": "Batata", "quantidade": "1"}].
    componentes: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    observacao: Mapped[str | None] = mapped_column(String(200))
    # Item incluso no rodízio da mesa (lançado a R$ 0, só cobra adicionais).
    rodizio: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    setor_preparo: Mapped[str] = mapped_column(String(10))
    # Cortesia da casa: `total` vai a zero e o valor que sairia fica aqui.
    cortesia_valor: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    cortesia_motivo: Mapped[str | None] = mapped_column(String(200))
    cortesia_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cortesia_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(10), server_default="normal", default="normal")
    motivo_cancelamento: Mapped[str | None] = mapped_column(String(200))
    cancelado_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )


TIPOS_CHAMADO = ("garcom", "conta")


class Chamado(IdMixin, LojaMixin, TimestampMixin, Base):
    """Cliente chamou o garçom ou pediu a conta."""

    __tablename__ = "chamado"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loja_id", "sessao_id"], ["sessao.loja_id", "sessao.id"], ondelete="CASCADE"
        ),
        Index("ix_chamado_loja_id_status", "loja_id", "status"),
        CheckConstraint(f"tipo IN ({_em(TIPOS_CHAMADO)})", name="tipo"),
        CheckConstraint("status IN ('aberto', 'atendido')", name="status"),
    )

    sessao_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tipo: Mapped[str] = mapped_column(String(10))
    # Do que o cliente precisa (código; vazio = só chamou).
    motivo: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(10), server_default="aberto", default="aberto")
    atendido_por: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )
    atendido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
