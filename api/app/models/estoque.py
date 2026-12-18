"""Estoque com ficha técnica.

Insumos (pão, queijo, refrigerante lata) têm saldo. A ficha técnica diz quanto
de cada insumo um produto (por unidade ou por kg) ou uma opção de adicional
consome. O pedido baixa o estoque; o cancelamento devolve. Todo movimento fica
registrado com o saldo depois dele.
"""

import uuid
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin

UNIDADES_INSUMO = ("un", "kg", "g", "l", "ml")
# entrada: compra; perda: quebra/vencido; contagem: inventário (saldo passa a
# ser o contado); baixa/estorno: pedidos.
TIPOS_MOVIMENTO_ESTOQUE = ("entrada", "perda", "contagem", "baixa", "estorno")


def _em(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _qtd() -> Mapped[Decimal]:
    return mapped_column(Numeric(14, 3), server_default="0", default=Decimal("0"))


class Insumo(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "insumo"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        Index("uq_insumo_loja_id_nome", "loja_id", text("lower(nome)"), unique=True),
        CheckConstraint(f"unidade IN ({_em(UNIDADES_INSUMO)})", name="unidade"),
        CheckConstraint("estoque_minimo >= 0", name="estoque_minimo"),
        ForeignKeyConstraint(
            ["loja_id", "fornecedor_id"],
            ["fornecedor.loja_id", "fornecedor.id"],
            ondelete="SET NULL (fornecedor_id)",
        ),
    )

    nome: Mapped[str] = mapped_column(String(80))
    unidade: Mapped[str] = mapped_column(String(3), server_default="un", default="un")
    # Pode ficar negativo por contagem/ajuste manual; o pedido não deixa.
    saldo: Mapped[Decimal] = _qtd()
    estoque_minimo: Mapped[Decimal] = _qtd()
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    # Compras: fornecedor habitual e custo da última entrada (por unidade do insumo).
    fornecedor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ultimo_custo: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))


class FichaTecnica(IdMixin, LojaMixin, TimestampMixin, Base):
    """Consumo de um insumo por 1 unidade (ou 1 kg) do produto, ou por opção."""

    __tablename__ = "ficha_tecnica"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loja_id", "insumo_id"], ["insumo.loja_id", "insumo.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["loja_id", "produto_id"], ["produto.loja_id", "produto.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["loja_id", "opcao_id"],
            ["opcao_adicional.loja_id", "opcao_adicional.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("(produto_id IS NULL) <> (opcao_id IS NULL)", name="alvo"),
        CheckConstraint("quantidade > 0", name="quantidade"),
        Index(
            "uq_ficha_tecnica_produto_insumo",
            "loja_id",
            "produto_id",
            "insumo_id",
            unique=True,
            postgresql_where=text("produto_id IS NOT NULL"),
        ),
        Index(
            "uq_ficha_tecnica_opcao_insumo",
            "loja_id",
            "opcao_id",
            "insumo_id",
            unique=True,
            postgresql_where=text("opcao_id IS NOT NULL"),
        ),
        Index("ix_ficha_tecnica_loja_id_insumo_id", "loja_id", "insumo_id"),
    )

    insumo_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    produto_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    opcao_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(14, 3))


class MovimentoEstoque(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "movimento_estoque"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loja_id", "insumo_id"], ["insumo.loja_id", "insumo.id"], ondelete="CASCADE"
        ),
        Index(
            "ix_movimento_estoque_loja_id_insumo_id_criado_em", "loja_id", "insumo_id", "criado_em"
        ),
        Index("ix_movimento_estoque_pedido_item_id", "pedido_item_id"),
        ForeignKeyConstraint(
            ["loja_id", "conta_pagar_id"],
            ["conta_pagar.loja_id", "conta_pagar.id"],
            ondelete="SET NULL (conta_pagar_id)",
        ),
        CheckConstraint(f"tipo IN ({_em(TIPOS_MOVIMENTO_ESTOQUE)})", name="tipo"),
    )

    insumo_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tipo: Mapped[str] = mapped_column(String(10))
    # Com sinal: entrada/estorno positivos, baixa/perda negativos.
    quantidade: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    saldo_apos: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    motivo: Mapped[str | None] = mapped_column(String(200))
    pedido_item_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("pedido_item.id", ondelete="SET NULL")
    )
    usuario_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL")
    )
    # Entrada de compra: valor pago pela linha e a conta a pagar que ela gerou.
    custo: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    conta_pagar_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
