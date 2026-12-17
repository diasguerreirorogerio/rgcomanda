"""Tabela `loja`: cada estabelecimento atendido pela plataforma."""

from typing import Any

import uuid

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, IdMixin, TimestampMixin

PLANOS = ("free", "basico", "pro")

CONFIG_PADRAO: dict[str, Any] = {
    "exigir_pagamento_antecipado": False,
    "aceitar_pagar_no_caixa": True,
    "taxa_servico_pct": "10.00",
    "exigir_confirmacao_primeiro_pedido": False,
    "fechar_conta_paga_auto": True,
    "sem_preparo_ja_entregue": False,
    "cozinha_alerta_amarelo_min": 10,
    "cozinha_alerta_vermelho_min": 20,
    "sessao_inatividade_horas": 6,
    "horario_funcionamento": {},
    "mensagem_boas_vindas": "",
}


class Loja(IdMixin, TimestampMixin, Base):
    __tablename__ = "loja"
    __table_args__ = (CheckConstraint("plano IN ('free', 'basico', 'pro')", name="plano"),)

    nome: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    cnpj: Mapped[str | None] = mapped_column(String(18))
    telefone: Mapped[str | None] = mapped_column(String(20))
    endereco: Mapped[str | None] = mapped_column(String(255))
    logo_url: Mapped[str | None] = mapped_column(String(500))
    cor_primaria: Mapped[str] = mapped_column(String(7), server_default="#C2410C")
    fuso: Mapped[str] = mapped_column(String(40), server_default="America/Sao_Paulo")
    ativo: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    # Pedidos pelo QR bloqueados por mensalidade em atraso ("inadimplencia").
    bloqueio: Mapped[str | None] = mapped_column(String(30))
    plano: Mapped[str] = mapped_column(String(10), server_default="free")
    # Filiais: lojas da mesma rede somam os relatórios para o dono.
    rede_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("rede.id", ondelete="SET NULL"), index=True
    )
    config: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )
