"""Tabelas das melhorias de dezembro/2026: NFC-e, TEF, promoções e cupons,
combos, avaliação, filiais (rede), avisos por WhatsApp e pedidos do iFood."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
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


def _fk(colunas: list[str], alvo: str, ondelete: str = "CASCADE") -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["loja_id", *colunas], [f"{alvo}.loja_id", f"{alvo}.id"], ondelete=ondelete
    )


def _em(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


# --- 1. NFC-e -----------------------------------------------------------------------

STATUS_FISCAL = ("pendente", "autorizada", "rejeitada", "erro", "cancelada")


class DocumentoFiscal(IdMixin, LojaMixin, TimestampMixin, Base):
    """NFC-e de uma conta fechada. Emitida em segundo plano pelo worker."""

    __tablename__ = "documento_fiscal"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        _fk(["sessao_id"], "sessao", ondelete="RESTRICT"),
        Index("ix_documento_fiscal_loja_id_status", "loja_id", "status"),
        Index("ix_documento_fiscal_loja_id_sessao_id", "loja_id", "sessao_id"),
        CheckConstraint(f"status IN ({_em(STATUS_FISCAL)})", name="status"),
    )

    sessao_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    provedor: Mapped[str] = mapped_column(String(20))
    ambiente: Mapped[str] = mapped_column(String(12), server_default="homologacao")
    status: Mapped[str] = mapped_column(String(10), server_default="pendente", default="pendente")
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # Identificação no emissor (ApiNotas) e na SEFAZ.
    externo_id: Mapped[str | None] = mapped_column(String(80))
    numero: Mapped[int | None] = mapped_column(Integer)
    serie: Mapped[int | None] = mapped_column(Integer)
    chave: Mapped[str | None] = mapped_column(String(44))
    protocolo: Mapped[str | None] = mapped_column(String(30))
    url_danfe: Mapped[str | None] = mapped_column(String(500))
    mensagem: Mapped[str | None] = mapped_column(String(500))
    tentativas: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    proxima_tentativa_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    emitido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resposta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


# --- 2. TEF --------------------------------------------------------------------------

STATUS_TEF = ("pendente", "processando", "aprovada", "negada", "cancelada", "erro")


class TransacaoTef(IdMixin, LojaMixin, TimestampMixin, Base):
    """Cobrança na maquininha integrada. Aprovada, vira um pagamento da conta."""

    __tablename__ = "transacao_tef"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        _fk(["sessao_id"], "sessao", ondelete="RESTRICT"),
        _fk(["turno_id"], "caixa_turno", ondelete="RESTRICT"),
        Index("ix_transacao_tef_loja_id_status", "loja_id", "status"),
        Index("ix_transacao_tef_loja_id_sessao_id", "loja_id", "sessao_id"),
        CheckConstraint(f"status IN ({_em(STATUS_TEF)})", name="status"),
        CheckConstraint("metodo IN ('credito', 'debito')", name="metodo"),
        CheckConstraint("valor > 0", name="valor"),
        CheckConstraint("parcelas BETWEEN 1 AND 12", name="parcelas"),
    )

    sessao_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    turno_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    pagamento_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("pagamento.id", ondelete="SET NULL")
    )
    provedor: Mapped[str] = mapped_column(String(20))
    metodo: Mapped[str] = mapped_column(String(8))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    parcelas: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    status: Mapped[str] = mapped_column(String(12), server_default="pendente", default="pendente")
    nsu: Mapped[str | None] = mapped_column(String(40))
    autorizacao: Mapped[str | None] = mapped_column(String(40))
    bandeira: Mapped[str | None] = mapped_column(String(30))
    mensagem: Mapped[str | None] = mapped_column(String(300))
    comprovante: Mapped[str | None] = mapped_column(Text)
    registrado_por: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


# --- 5. Promoções e cupons ----------------------------------------------------------


class Promocao(IdMixin, LojaMixin, TimestampMixin, Base):
    """Preço promocional por dia e horário (ex.: happy hour), por produto ou categoria."""

    __tablename__ = "promocao"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        Index("ix_promocao_loja_id_ativo", "loja_id", "ativo"),
        CheckConstraint("tipo IN ('percentual', 'preco_fixo')", name="tipo"),
        CheckConstraint("valor >= 0", name="valor"),
        CheckConstraint("tipo <> 'percentual' OR valor <= 100", name="percentual"),
    )

    nome: Mapped[str] = mapped_column(String(80))
    tipo: Mapped[str] = mapped_column(String(12))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    # Ids (texto) dos produtos e das categorias alcançados.
    produtos: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    categorias: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), default=list
    )
    # {"inicio": "17:00", "fim": "19:00", "dias": [0..6]} no fuso da loja; nulo = o dia todo.
    horario: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    valida_de: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valida_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)


class Cupom(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "cupom"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        UniqueConstraint("loja_id", "codigo"),
        CheckConstraint("tipo IN ('percentual', 'valor')", name="tipo"),
        CheckConstraint("valor > 0", name="valor"),
        CheckConstraint("tipo <> 'percentual' OR valor <= 100", name="percentual"),
        CheckConstraint("usos >= 0", name="usos"),
        _fk(["cliente_fidelidade_id"], "cliente_fidelidade"),
        Index(
            "uq_cupom_aniversario",
            "loja_id",
            "cliente_fidelidade_id",
            "aniversario_ano",
            unique=True,
            postgresql_where=text("aniversario_ano IS NOT NULL"),
        ),
    )

    codigo: Mapped[str] = mapped_column(String(30))
    descricao: Mapped[str | None] = mapped_column(String(120))
    tipo: Mapped[str] = mapped_column(String(12))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    pedido_minimo: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), server_default="0", default=Decimal("0.00")
    )
    valido_ate: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    limite_usos: Mapped[int | None] = mapped_column(Integer)
    usos: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    # Cupom pessoal (ex.: aniversário): só vale na conta deste cliente da fidelidade.
    cliente_fidelidade_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Cupom de aniversário: ano de referência (um por cliente por ano).
    aniversario_ano: Mapped[int | None] = mapped_column(Integer)


# --- 6. Combos ----------------------------------------------------------------------


class ComboItem(IdMixin, LojaMixin, TimestampMixin, Base):
    """Item que faz parte de um combo (o combo é um produto com preço próprio)."""

    __tablename__ = "combo_item"
    __table_args__ = (
        _fk(["combo_id"], "produto"),
        _fk(["produto_id"], "produto"),
        UniqueConstraint("loja_id", "combo_id", "produto_id"),
        CheckConstraint("combo_id <> produto_id", name="nao_inclui_a_si"),
        CheckConstraint("quantidade > 0", name="quantidade"),
    )

    combo_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    produto_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    quantidade: Mapped[Decimal] = mapped_column(Numeric(12, 3), server_default="1")
    ordem: Mapped[int] = mapped_column(Integer, server_default="0", default=0)


# --- 7. Avaliação -------------------------------------------------------------------


class Avaliacao(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "avaliacao"
    __table_args__ = (
        _fk(["sessao_id"], "sessao"),
        UniqueConstraint("loja_id", "sessao_id"),
        Index("ix_avaliacao_loja_id_criado_em", "loja_id", "criado_em"),
        CheckConstraint("nota BETWEEN 1 AND 5", name="nota"),
    )

    sessao_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    nota: Mapped[int] = mapped_column(Integer)
    comentario: Mapped[str | None] = mapped_column(String(500))


# --- 4. WhatsApp --------------------------------------------------------------------


class MensagemWhatsapp(IdMixin, LojaMixin, TimestampMixin, Base):
    """Aviso ao cliente (fila: o worker envia). Um por pedido e motivo, ou
    um por cliente da fidelidade e motivo (ex.: cupom de aniversário)."""

    __tablename__ = "mensagem_whatsapp"
    __table_args__ = (
        _fk(["pedido_id"], "pedido"),
        _fk(["cliente_fidelidade_id"], "cliente_fidelidade"),
        _fk(["fila_espera_id"], "fila_espera"),
        UniqueConstraint("loja_id", "pedido_id", "motivo"),
        Index("ix_mensagem_whatsapp_loja_id_status", "loja_id", "status"),
        CheckConstraint("status IN ('pendente', 'enviada', 'falhou')", name="status"),
        CheckConstraint(
            "pedido_id IS NOT NULL OR cliente_fidelidade_id IS NOT NULL "
            "OR fila_espera_id IS NOT NULL",
            name="destino",
        ),
    )

    pedido_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    cliente_fidelidade_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    fila_espera_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    motivo: Mapped[str] = mapped_column(String(20))
    telefone: Mapped[str] = mapped_column(String(20))
    texto: Mapped[str] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(10), server_default="pendente", default="pendente")
    tentativas: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    erro: Mapped[str | None] = mapped_column(String(300))
    enviada_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- 10. iFood ----------------------------------------------------------------------


class PedidoIfood(IdMixin, LojaMixin, TimestampMixin, Base):
    """Pedido recebido do iFood, ligado ao pedido do RG Comanda."""

    __tablename__ = "pedido_ifood"
    __table_args__ = (
        _fk(["pedido_id"], "pedido", ondelete="SET NULL (pedido_id)"),
        UniqueConstraint("loja_id", "ifood_id"),
        Index("ix_pedido_ifood_loja_id_pedido_id", "loja_id", "pedido_id"),
    )

    ifood_id: Mapped[str] = mapped_column(String(64))
    codigo_exibicao: Mapped[str | None] = mapped_column(String(20))
    pedido_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status_ifood: Mapped[str] = mapped_column(String(30))
    # Ação a enviar ao iFood ("confirmar", "pronto", "despachar"), feita pelo worker.
    acao_pendente: Mapped[str | None] = mapped_column(String(20))
    erro: Mapped[str | None] = mapped_column(String(300))
    dados: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
