"""Tabela `loja`: cada estabelecimento atendido pela plataforma."""

import uuid
from typing import Any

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
    "horarios_extras": [],
    "dias_especiais": [],
    "mensagem_boas_vindas": "",
    # Wi-Fi mostrado no cardápio do QR (nunca no link de pedido online).
    "wifi_nome": "",
    "wifi_senha": "",
    # Comissão padrão do garçom sobre o consumo das mesas dele (0 = sem comissão).
    "comissao_pct": "0.00",
    # Couvert artístico e consumação mínima por pessoa (mesa; 0 = sem cobrança).
    "couvert_valor": "0.00",
    "consumacao_minima_valor": "0.00",
    # Avaliação no Google depois de uma nota boa.
    # Meta de vendas do dia, na tela inicial do admin (0 = sem meta).
    "meta_dia": "0.00",
    # Mostra ao cliente o tempo de preparo estimado pelos últimos pedidos.
    "mostrar_tempo_preparo": False,
    # Seção "Mais pedidos" no cardápio, calculada pelos últimos 30 dias.
    "mostrar_mais_pedidos": False,
    # Máximo de unidades do mesmo produto por pedido do cliente (0 = sem limite).
    "max_unidades_pedido": 0,
    # Maior desconto que o gerente dá, em % da conta (100 = sem limite; dono não tem).
    "desconto_max_gerente_pct": "100.00",
    # Avisa o caixa quando a gaveta passa deste valor (0 = sem aviso).
    "limite_gaveta": "0.00",
    "google_avaliacao_url": "",
    "google_avaliacao_nota_minima": 5,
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
    cor_primaria: Mapped[str] = mapped_column(String(7), server_default="#1F6FEB")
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
