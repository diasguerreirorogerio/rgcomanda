"""Rodada 4: nota de compra importada do XML, de-para de itens do fornecedor,
repasses recebidos (conferência de cartões), rodízio e ponto dos funcionários.

Tudo com `loja_id` e chave estrangeira composta `(loja_id, id)`, como o resto
do sistema: o banco impede ligar um registro a outro de outra loja.
"""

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
    Numeric,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin

# Formas de recebimento que caem na conta depois (com taxa da adquirente/app).
ORIGENS_REPASSE = ("credito", "debito", "voucher", "cartao_online", "ifood", "app_delivery")
TIPOS_PONTO_REGISTRO = ("entrada", "saida")
ORIGENS_PONTO_REGISTRO = ("app", "ajuste")


def _em(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _fk(colunas: list[str], alvo: str, ondelete: str = "CASCADE") -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["loja_id", *colunas], [f"{alvo}.loja_id", f"{alvo}.id"], ondelete=ondelete
    )


def _usuario() -> Mapped[uuid.UUID | None]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL"))


# --- Nota de compra (XML da NF-e) --------------------------------------------------------


class NotaCompra(IdMixin, LojaMixin, TimestampMixin, Base):
    """NF-e de compra importada: a chave impede importar a mesma nota duas vezes."""

    __tablename__ = "nota_compra"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        UniqueConstraint("loja_id", "chave"),
        _fk(["fornecedor_id"], "fornecedor", ondelete="SET NULL (fornecedor_id)"),
        _fk(["conta_pagar_id"], "conta_pagar", ondelete="SET NULL (conta_pagar_id)"),
        Index("ix_nota_compra_loja_id_criado_em", "loja_id", "criado_em"),
        CheckConstraint("length(chave) = 44", name="chave"),
    )

    chave: Mapped[str] = mapped_column(String(44))
    numero: Mapped[str | None] = mapped_column(String(20))
    serie: Mapped[str | None] = mapped_column(String(5))
    emitida_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fornecedor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    valor_total: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # Primeira conta a pagar gerada (as outras parcelas levam o mesmo documento).
    conta_pagar_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    itens: Mapped[int] = mapped_column(server_default="0", default=0)
    importada_por: Mapped[uuid.UUID | None] = _usuario()


class ItemFornecedor(IdMixin, LojaMixin, TimestampMixin, Base):
    """De-para: o código do produto na nota do fornecedor vira um insumo da loja,
    com o fator de conversão (ex.: 1 caixa = 12 un). Lembrado para a próxima nota."""

    __tablename__ = "item_fornecedor"
    __table_args__ = (
        UniqueConstraint("loja_id", "fornecedor_id", "codigo"),
        _fk(["fornecedor_id"], "fornecedor"),
        _fk(["insumo_id"], "insumo"),
        CheckConstraint("fator > 0", name="fator"),
    )

    fornecedor_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    codigo: Mapped[str] = mapped_column(String(60))
    insumo_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    fator: Mapped[Decimal] = mapped_column(Numeric(14, 6), server_default="1", default=Decimal("1"))


# --- Conferência de cartões e repasses ---------------------------------------------------


class RepasseRecebido(IdMixin, LojaMixin, TimestampMixin, Base):
    """Valor que caiu na conta (extrato da maquininha, iFood ou app), lançado à
    mão ou importado de CSV, para comparar com o previsto pelas vendas."""

    __tablename__ = "repasse_recebido"
    __table_args__ = (
        Index("ix_repasse_recebido_loja_id_data", "loja_id", "data"),
        CheckConstraint(f"origem IN ({_em(ORIGENS_REPASSE)})", name="origem"),
    )

    data: Mapped[date] = mapped_column(Date)
    origem: Mapped[str] = mapped_column(String(15))
    # Pode ser negativo (ajuste, chargeback).
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    descricao: Mapped[str | None] = mapped_column(String(120))
    criado_por: Mapped[uuid.UUID | None] = _usuario()


# --- Rodízio ---------------------------------------------------------------------------


class Rodizio(IdMixin, LojaMixin, TimestampMixin, Base):
    """Preço por pessoa; os produtos das categorias incluídas saem sem cobrar
    item a item enquanto a mesa está no rodízio."""

    __tablename__ = "rodizio"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        Index("uq_rodizio_loja_id_nome", "loja_id", text("lower(nome)"), unique=True),
        CheckConstraint("preco_adulto > 0", name="preco_adulto"),
        CheckConstraint("preco_crianca IS NULL OR preco_crianca >= 0", name="preco_crianca"),
    )

    nome: Mapped[str] = mapped_column(String(60))
    preco_adulto: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    preco_crianca: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    # Ids (texto) das categorias incluídas.
    categorias: Mapped[list[Any]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)


# --- Ponto dos funcionários --------------------------------------------------------------


class PontoRegistro(IdMixin, LojaMixin, TimestampMixin, Base):
    """Marcação de entrada ou saída. Nada é apagado: ajuste vira um registro
    novo (origem "ajuste", com motivo) e a marcação errada fica cancelada."""

    __tablename__ = "ponto_registro"
    __table_args__ = (
        Index(
            "ix_ponto_registro_loja_id_usuario_id_registrado_em",
            "loja_id",
            "usuario_id",
            "registrado_em",
        ),
        CheckConstraint(f"tipo IN ({_em(TIPOS_PONTO_REGISTRO)})", name="tipo"),
        CheckConstraint(f"origem IN ({_em(ORIGENS_PONTO_REGISTRO)})", name="origem"),
        CheckConstraint("origem = 'app' OR motivo IS NOT NULL", name="motivo_ajuste"),
    )

    usuario_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="CASCADE")
    )
    tipo: Mapped[str] = mapped_column(String(7))
    registrado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    origem: Mapped[str] = mapped_column(String(6), server_default="app", default="app")
    motivo: Mapped[str | None] = mapped_column(String(200))
    criado_por: Mapped[uuid.UUID | None] = _usuario()
    cancelado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelado_por: Mapped[uuid.UUID | None] = _usuario()
    motivo_cancelamento: Mapped[str | None] = mapped_column(String(200))
