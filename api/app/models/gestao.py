"""Reservas de mesa, entregadores, fornecedores e contas a pagar.

Tudo com `loja_id` e chave estrangeira composta `(loja_id, id)`, como o resto
do sistema: o banco impede ligar uma reserva a uma mesa de outra loja.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal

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
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin

STATUS_RESERVA = ("pendente", "confirmada", "chegou", "cancelada", "nao_veio")
ORIGENS_RESERVA = ("link", "equipe")
STATUS_ENTREGA = ("atribuida", "saiu", "entregue", "cancelada")
STATUS_CONTA_PAGAR = ("aberta", "paga", "cancelada")


def _em(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _fk(colunas: list[str], alvo: str, ondelete: str = "CASCADE") -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["loja_id", *colunas], [f"{alvo}.loja_id", f"{alvo}.id"], ondelete=ondelete
    )


def _usuario() -> Mapped[uuid.UUID | None]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL"))


def _dinheiro() -> Mapped[Decimal]:
    return mapped_column(Numeric(12, 2), server_default="0", default=Decimal("0.00"))


# --- Reserva de mesa ------------------------------------------------------------------


class Reserva(IdMixin, LojaMixin, TimestampMixin, Base):
    """Reserva feita pelo cliente no link da loja (ou pela equipe)."""

    __tablename__ = "reserva"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        _fk(["ponto_id"], "ponto_atendimento", ondelete="SET NULL (ponto_id)"),
        Index("ix_reserva_loja_id_inicio", "loja_id", "inicio"),
        CheckConstraint(f"status IN ({_em(STATUS_RESERVA)})", name="status"),
        CheckConstraint(f"origem IN ({_em(ORIGENS_RESERVA)})", name="origem"),
        CheckConstraint("pessoas BETWEEN 1 AND 99", name="pessoas"),
        CheckConstraint("duracao_min BETWEEN 15 AND 600", name="duracao"),
    )

    # Mesa escolhida pela equipe (o cliente só pede dia, hora e pessoas).
    ponto_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    nome: Mapped[str] = mapped_column(String(60))
    telefone: Mapped[str] = mapped_column(String(13))  # só dígitos, com DDD
    pessoas: Mapped[int] = mapped_column(Integer)
    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duracao_min: Mapped[int] = mapped_column(Integer, server_default="120", default=120)
    observacao: Mapped[str | None] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(12), server_default="pendente", default="pendente")
    origem: Mapped[str] = mapped_column(String(10), server_default="link", default="link")
    # Segredo do link de acompanhamento que o cliente recebe (ver e cancelar).
    token: Mapped[str] = mapped_column(String(64), unique=True)
    criada_por: Mapped[uuid.UUID | None] = _usuario()
    atualizada_por: Mapped[uuid.UUID | None] = _usuario()


# --- Entregadores ---------------------------------------------------------------------


class Entregador(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "entregador"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        Index("uq_entregador_loja_id_nome", "loja_id", text("lower(nome)"), unique=True),
        CheckConstraint("taxa_padrao >= 0", name="taxa_padrao"),
    )

    nome: Mapped[str] = mapped_column(String(60))
    telefone: Mapped[str | None] = mapped_column(String(13))
    # Quanto o entregador ganha por entrega (vazio usa a taxa cobrada do cliente).
    taxa_padrao: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)


class Entrega(IdMixin, LojaMixin, TimestampMixin, Base):
    """Uma entrega (pedido online para entrega) passada a um entregador."""

    __tablename__ = "entrega"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        _fk(["sessao_id"], "sessao"),
        _fk(["entregador_id"], "entregador", ondelete="RESTRICT"),
        # Uma entrega ativa por conta (cancelar libera para outro entregador).
        Index(
            "uq_entrega_sessao_ativa",
            "loja_id",
            "sessao_id",
            unique=True,
            postgresql_where=text("status <> 'cancelada'"),
        ),
        Index(
            "ix_entrega_loja_id_entregador_id_criado_em", "loja_id", "entregador_id", "criado_em"
        ),
        CheckConstraint(f"status IN ({_em(STATUS_ENTREGA)})", name="status"),
        CheckConstraint("taxa >= 0", name="taxa"),
    )

    sessao_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    entregador_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    taxa: Mapped[Decimal] = _dinheiro()
    status: Mapped[str] = mapped_column(String(10), server_default="atribuida", default="atribuida")
    saiu_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    entregue_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Acerto do dia: quando a loja pagou o entregador por esta entrega.
    acertada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    acertada_por: Mapped[uuid.UUID | None] = _usuario()
    atribuida_por: Mapped[uuid.UUID | None] = _usuario()
    # Rastreio: link do cliente (só lê) e link do entregador (manda a posição).
    rastreio_token: Mapped[str | None] = mapped_column(String(64), unique=True)
    entregador_token: Mapped[str | None] = mapped_column(String(64), unique=True)
    # Última posição do entregador (sem histórico, só enquanto a entrega anda).
    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    precisao_m: Mapped[int | None] = mapped_column(Integer)
    posicao_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Fornecedores e contas a pagar ----------------------------------------------------


class Fornecedor(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "fornecedor"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        Index("uq_fornecedor_loja_id_nome", "loja_id", text("lower(nome)"), unique=True),
    )

    nome: Mapped[str] = mapped_column(String(80))
    documento: Mapped[str | None] = mapped_column(String(18))  # CNPJ/CPF, só dígitos
    telefone: Mapped[str | None] = mapped_column(String(13))
    email: Mapped[str | None] = mapped_column(String(254))
    observacao: Mapped[str | None] = mapped_column(String(300))
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)


class ContaPagar(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "conta_pagar"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        _fk(["fornecedor_id"], "fornecedor", ondelete="RESTRICT"),
        Index("ix_conta_pagar_loja_id_status_vencimento", "loja_id", "status", "vencimento"),
        CheckConstraint(f"status IN ({_em(STATUS_CONTA_PAGAR)})", name="status"),
        CheckConstraint("valor > 0", name="valor"),
    )

    fornecedor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    descricao: Mapped[str] = mapped_column(String(120))
    # Número da nota ou do boleto.
    documento: Mapped[str | None] = mapped_column(String(60))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    vencimento: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10), server_default="aberta", default="aberta")
    pago_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pago_por: Mapped[uuid.UUID | None] = _usuario()
    forma_pagamento: Mapped[str | None] = mapped_column(String(30))
    observacao: Mapped[str | None] = mapped_column(String(300))
    criada_por: Mapped[uuid.UUID | None] = _usuario()
