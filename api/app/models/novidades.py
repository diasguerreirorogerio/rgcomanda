"""Lista de espera, etiquetas de produção, lotes com validade, vale-presente e
pedidos de outros apps de delivery (Rappi, 99Food, aiqfome).

Tudo com `loja_id` e chave estrangeira composta `(loja_id, id)`, como o resto
do sistema: o banco impede ligar um registro a outro de outra loja.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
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
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, LojaMixin, TimestampMixin

STATUS_FILA = ("aguardando", "chamado", "sentou", "desistiu", "nao_veio")
ORIGENS_FILA = ("qr", "equipe")
STATUS_ETIQUETA = ("pendente", "impressa", "cancelada")
STATUS_VALE = ("pendente", "ativo", "cancelado", "expirado")
ORIGENS_VALE = ("online", "balcao")
TIPOS_MOVIMENTO_VALE = ("ativacao", "uso", "estorno", "cancelamento")
APPS_DELIVERY = ("rappi", "99food", "aiqfome")


def _em(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


def _fk(colunas: list[str], alvo: str, ondelete: str = "CASCADE") -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["loja_id", *colunas], [f"{alvo}.loja_id", f"{alvo}.id"], ondelete=ondelete
    )


def _usuario() -> Mapped[uuid.UUID | None]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("usuario.id", ondelete="SET NULL"))


# --- 1. Lista de espera -----------------------------------------------------------------


class FilaEspera(IdMixin, LojaMixin, TimestampMixin, Base):
    """Um grupo esperando mesa. Entra pelo QR da porta (ou a equipe põe na fila)."""

    __tablename__ = "fila_espera"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        _fk(["ponto_id"], "ponto_atendimento", ondelete="SET NULL (ponto_id)"),
        Index("ix_fila_espera_loja_id_status_criado_em", "loja_id", "status", "criado_em"),
        CheckConstraint(f"status IN ({_em(STATUS_FILA)})", name="status"),
        CheckConstraint(f"origem IN ({_em(ORIGENS_FILA)})", name="origem"),
        CheckConstraint("pessoas BETWEEN 1 AND 99", name="pessoas"),
    )

    nome: Mapped[str] = mapped_column(String(60))
    telefone: Mapped[str | None] = mapped_column(String(13))  # só dígitos, com DDD
    pessoas: Mapped[int] = mapped_column(Integer)
    observacao: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(
        String(12), server_default="aguardando", default="aguardando"
    )
    origem: Mapped[str] = mapped_column(String(10), server_default="qr", default="qr")
    # Segredo do link que o cliente recebe (ver a posição e desistir).
    token: Mapped[str] = mapped_column(String(64), unique=True)
    # Mesa indicada quando a equipe chama o grupo.
    ponto_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    chamado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vezes_chamado: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    encerrado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_por: Mapped[uuid.UUID | None] = _usuario()
    atualizado_por: Mapped[uuid.UUID | None] = _usuario()


# --- 4. Etiquetas de produção ---------------------------------------------------------


class Etiqueta(IdMixin, LojaMixin, TimestampMixin, Base):
    """Etiqueta de produção (data de preparo e validade), impressa pelo agente
    local na impressora escolhida, ou no navegador."""

    __tablename__ = "etiqueta"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        ForeignKeyConstraint(
            ["loja_id", "produto_id"],
            ["produto.loja_id", "produto.id"],
            ondelete="SET NULL (produto_id)",
        ),
        ForeignKeyConstraint(
            ["loja_id", "insumo_id"],
            ["insumo.loja_id", "insumo.id"],
            ondelete="SET NULL (insumo_id)",
        ),
        ForeignKeyConstraint(
            ["loja_id", "impressora_id"],
            ["impressora.loja_id", "impressora.id"],
            ondelete="SET NULL (impressora_id)",
        ),
        Index("ix_etiqueta_loja_id_status_criado_em", "loja_id", "status", "criado_em"),
        CheckConstraint(f"status IN ({_em(STATUS_ETIQUETA)})", name="status"),
        CheckConstraint("copias BETWEEN 1 AND 50", name="copias"),
        CheckConstraint("validade_em > preparado_em", name="validade"),
    )

    produto_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    insumo_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    nome: Mapped[str] = mapped_column(String(80))
    preparado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    validade_em: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    conservacao: Mapped[str | None] = mapped_column(String(40))  # "Refrigerado 0 a 5 °C"
    lote: Mapped[str | None] = mapped_column(String(30))
    responsavel: Mapped[str] = mapped_column(String(60))
    copias: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    # Vazio: qualquer impressora ativa da loja pode imprimir.
    impressora_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(String(10), server_default="pendente", default="pendente")
    impressa_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_por: Mapped[uuid.UUID | None] = _usuario()


# --- 5. Validade e lotes no estoque ------------------------------------------------------


class LoteInsumo(IdMixin, LojaMixin, TimestampMixin, Base):
    """Lote de um insumo com data de validade. Nasce na entrada; o saldo do lote
    cai primeiro nos que vencem antes (baixas, perdas e contagens)."""

    __tablename__ = "lote_insumo"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        _fk(["insumo_id"], "insumo"),
        Index("ix_lote_insumo_loja_id_insumo_id_validade", "loja_id", "insumo_id", "validade"),
        Index(
            "ix_lote_insumo_loja_id_validade_ativos",
            "loja_id",
            "validade",
            postgresql_where=text("saldo > 0"),
        ),
        CheckConstraint("quantidade > 0", name="quantidade"),
        CheckConstraint("saldo >= 0 AND saldo <= quantidade", name="saldo"),
    )

    insumo_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    codigo: Mapped[str | None] = mapped_column(String(30))  # número do lote do fornecedor
    validade: Mapped[date] = mapped_column(Date)
    quantidade: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    saldo: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    descartado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    criado_por: Mapped[uuid.UUID | None] = _usuario()


# --- 6. Vale-presente -----------------------------------------------------------------


class ValePresente(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "vale_presente"
    __table_args__ = (
        UniqueConstraint("loja_id", "id"),
        UniqueConstraint("loja_id", "codigo"),
        UniqueConstraint("token"),
        UniqueConstraint("txid"),
        Index("ix_vale_presente_loja_id_status", "loja_id", "status"),
        CheckConstraint(f"status IN ({_em(STATUS_VALE)})", name="status"),
        CheckConstraint(f"origem IN ({_em(ORIGENS_VALE)})", name="origem"),
        CheckConstraint("valor > 0", name="valor"),
        CheckConstraint("saldo >= 0 AND saldo <= valor", name="saldo"),
    )

    # Código que o presenteado mostra no caixa (é o segredo do vale).
    codigo: Mapped[str] = mapped_column(String(14))
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    saldo: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(10), server_default="pendente", default="pendente")
    origem: Mapped[str] = mapped_column(String(10))
    comprador_nome: Mapped[str] = mapped_column(String(60))
    comprador_telefone: Mapped[str | None] = mapped_column(String(13))
    presenteado_nome: Mapped[str | None] = mapped_column(String(60))
    mensagem: Mapped[str | None] = mapped_column(String(200))
    validade: Mapped[date] = mapped_column(Date)
    # Link do comprador (ver o pagamento e, depois de pago, o vale).
    token: Mapped[str] = mapped_column(String(64))
    # Pagamento: Pix online (txid) ou registrado no balcão (forma_pagamento).
    forma_pagamento: Mapped[str | None] = mapped_column(String(20))
    psp: Mapped[str | None] = mapped_column(String(30))
    txid: Mapped[str | None] = mapped_column(String(35))
    copia_cola: Mapped[str | None] = mapped_column(String(512))
    qr_base64: Mapped[str | None] = mapped_column(String)
    expira_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pago_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    vendido_por: Mapped[uuid.UUID | None] = _usuario()
    cancelado_por: Mapped[uuid.UUID | None] = _usuario()
    motivo_cancelamento: Mapped[str | None] = mapped_column(String(200))


class MovimentoVale(IdMixin, LojaMixin, TimestampMixin, Base):
    __tablename__ = "movimento_vale"
    __table_args__ = (
        _fk(["vale_id"], "vale_presente"),
        ForeignKeyConstraint(["pagamento_id"], ["pagamento.id"], ondelete="SET NULL"),
        Index("ix_movimento_vale_loja_id_vale_id_criado_em", "loja_id", "vale_id", "criado_em"),
        Index("ix_movimento_vale_pagamento_id", "pagamento_id"),
        CheckConstraint(f"tipo IN ({_em(TIPOS_MOVIMENTO_VALE)})", name="tipo"),
    )

    vale_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    tipo: Mapped[str] = mapped_column(String(12))
    # Com sinal: ativação e estorno positivos, uso e cancelamento negativos.
    valor: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    saldo_apos: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    pagamento_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    usuario_id: Mapped[uuid.UUID | None] = _usuario()


# --- 10. Outros apps de delivery ------------------------------------------------------


class PedidoApp(IdMixin, LojaMixin, TimestampMixin, Base):
    """Pedido recebido de um app de delivery (Rappi, 99Food, aiqfome)."""

    __tablename__ = "pedido_app"
    __table_args__ = (
        _fk(["pedido_id"], "pedido", ondelete="SET NULL (pedido_id)"),
        UniqueConstraint("loja_id", "app", "externo_id"),
        Index("ix_pedido_app_loja_id_pedido_id", "loja_id", "pedido_id"),
        CheckConstraint(f"app IN ({_em(APPS_DELIVERY)})", name="app"),
    )

    app: Mapped[str] = mapped_column(String(10))
    externo_id: Mapped[str] = mapped_column(String(64))
    codigo_exibicao: Mapped[str | None] = mapped_column(String(20))
    pedido_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status_app: Mapped[str] = mapped_column(String(30))
    # Ação a devolver ao app ("confirmar", "pronto"), feita pelo worker.
    acao_pendente: Mapped[str | None] = mapped_column(String(20))
    erro: Mapped[str | None] = mapped_column(String(300))
    dados: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
