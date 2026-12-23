"""Cardápio: categorias, produtos, grupos/opções de adicionais e sugestões.

Referências entre tabelas usam chave estrangeira composta `(loja_id, id)`,
para que o banco impeça ligar um produto a uma categoria (ou grupo, ou
sugestão) de outra loja, mesmo que a aplicação erre. As FKs não passam pelo
RLS, então essa trava é necessária além dele.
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
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin

SETORES = ("cozinha", "chapa", "bar", "balcao", "nenhum")
UNIDADES = ("un", "kg")


def _fk(colunas: list[str], alvo: str, ondelete: str = "CASCADE") -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["loja_id", *colunas], [f"{alvo}.loja_id", f"{alvo}.id"], ondelete=ondelete
    )


class Categoria(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "categoria"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        Index("ix_categoria_loja_id_ordem", "loja_id", "ordem"),
    )

    nome: Mapped[str] = mapped_column(String(80))
    ordem: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    # Ex.: {"inicio": "06:00", "fim": "11:00", "dias": [0, 1, 2, 3, 4, 5, 6]} (0 = segunda).
    horario_disponivel: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # {"en": {"nome": ...}, "es": {...}}: o cliente troca o idioma no celular.
    traducoes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class Produto(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "produto"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        _fk(["categoria_id"], "categoria", ondelete="RESTRICT"),
        Index("ix_produto_loja_id_categoria_id_ordem", "loja_id", "categoria_id", "ordem"),
        Index(
            "uq_produto_loja_id_codigo",
            "loja_id",
            "codigo",
            unique=True,
            postgresql_where=text("codigo IS NOT NULL"),
        ),
        CheckConstraint("preco >= 0", name="preco"),
        CheckConstraint(
            "(preco_agendado IS NULL) = (preco_agendado_em IS NULL) "
            "AND (preco_agendado IS NULL OR preco_agendado >= 0)",
            name="preco_agendado",
        ),
        CheckConstraint("unidade IN ('un', 'kg')", name="unidade"),
        CheckConstraint(
            "setor_preparo IN ('cozinha', 'chapa', 'bar', 'balcao', 'nenhum')", name="setor"
        ),
    )

    categoria_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    nome: Mapped[str] = mapped_column(String(120))
    descricao: Mapped[str | None] = mapped_column(Text)
    preco: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    unidade: Mapped[str] = mapped_column(String(2), server_default="un", default="un")
    foto_url: Mapped[str | None] = mapped_column(String(500))
    foto_thumb_url: Mapped[str | None] = mapped_column(String(500))
    setor_preparo: Mapped[str] = mapped_column(
        String(10), server_default="cozinha", default="cozinha"
    )
    disponivel: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    # Ficou indisponível porque um insumo acabou: volta sozinho na reposição.
    esgotado_auto: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False
    )
    # Esgotado só por hoje: o worker devolve ao cardápio nesta hora.
    volta_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    destaque: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    ordem: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    codigo: Mapped[str | None] = mapped_column(String(30))
    # NFC-e: {"ncm", "cfop", "csosn", "cest"}; vazio usa o padrão da loja.
    fiscal: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # {"en": {"nome": ..., "descricao": ...}, "es": {...}}.
    traducoes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Alérgenos e restrições (códigos de `ALERGENOS`), mostrados e filtráveis no cardápio.
    alergenos: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    # Etiqueta de produção: validade depois de pronto, em horas (vazio: sem sugestão).
    validade_horas: Mapped[int | None] = mapped_column(Integer)
    # Fora do cardápio do cliente: só a equipe lança.
    so_equipe: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    # Quanto dá para vender por dia (vazio: sem limite).
    limite_dia: Mapped[int | None] = mapped_column(Integer)
    # "Serve 2 pessoas" no cardápio (vazio: não mostra).
    serve_pessoas: Mapped[int | None] = mapped_column(Integer)
    # Preço que passa a valer no começo desse dia, no fuso da loja (o worker aplica).
    preco_agendado: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    preco_agendado_em: Mapped[date | None] = mapped_column(Date)
    # Botões de observação no pedido ("sem cebola").
    observacoes_rapidas: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )


class GrupoAdicional(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "grupo_adicional"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        Index("ix_grupo_adicional_loja_id_nome", "loja_id", "nome"),
        CheckConstraint("min_escolhas >= 0", name="min"),
        CheckConstraint("max_escolhas >= 1 AND max_escolhas >= min_escolhas", name="max"),
        CheckConstraint("obrigatorio = (min_escolhas >= 1)", name="obrigatorio"),
    )

    nome: Mapped[str] = mapped_column(String(80))
    min_escolhas: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    max_escolhas: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    obrigatorio: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), default=False)
    traducoes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class OpcaoAdicional(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "opcao_adicional"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        _fk(["grupo_id"], "grupo_adicional"),
        Index("ix_opcao_adicional_loja_id_grupo_id_ordem", "loja_id", "grupo_id", "ordem"),
        CheckConstraint("preco_extra >= 0", name="preco_extra"),
    )

    grupo_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    nome: Mapped[str] = mapped_column(String(80))
    preco_extra: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), server_default="0", default=Decimal("0")
    )
    disponivel: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    esgotado_auto: Mapped[bool] = mapped_column(
        Boolean, server_default=text("false"), default=False
    )
    ordem: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    traducoes: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class ProdutoGrupoAdicional(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "produto_grupo_adicional"
    __table_args__ = (
        _fk(["produto_id"], "produto"),
        _fk(["grupo_id"], "grupo_adicional"),
        UniqueConstraint("loja_id", "produto_id", "grupo_id"),
        Index("ix_produto_grupo_adicional_loja_id_grupo_id", "loja_id", "grupo_id"),
    )

    produto_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    grupo_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    ordem: Mapped[int] = mapped_column(Integer, server_default="0", default=0)


class Sugestao(IdMixin, LojaMixin, TimestampMixin, Base):
    """'Leve também': ao ver `produto_id`, sugerir `produto_sugerido_id`."""

    __tablename__ = "sugestao"
    __table_args__ = (
        ForeignKeyConstraint(
            ["loja_id", "produto_id"], ["produto.loja_id", "produto.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(
            ["loja_id", "produto_sugerido_id"],
            ["produto.loja_id", "produto.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("loja_id", "produto_id", "produto_sugerido_id"),
        CheckConstraint("produto_id <> produto_sugerido_id", name="nao_sugere_a_si"),
    )

    produto_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    produto_sugerido_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    ordem: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
