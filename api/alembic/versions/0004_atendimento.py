"""atendimento: pontos, sessoes e pedidos

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.rls import desabilitar_rls, habilitar_rls

TABELAS = ("ponto_atendimento", "sessao", "contador_pedido", "pedido", "pedido_item")

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "contador_pedido",
        sa.Column("loja_id", sa.UUID(), nullable=False),
        sa.Column("data_ref", sa.Date(), nullable=False),
        sa.Column("ultimo", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["loja_id"],
            ["loja.id"],
            name=op.f("fk_contador_pedido_loja_id_loja"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("loja_id", "data_ref", name=op.f("pk_contador_pedido")),
    )
    op.create_table(
        "ponto_atendimento",
        sa.Column("tipo", sa.String(length=10), server_default="mesa", nullable=False),
        sa.Column("identificador", sa.String(length=40), nullable=False),
        sa.Column("qr_token", sa.String(length=64), nullable=False),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("loja_id", sa.UUID(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "tipo IN ('mesa', 'balcao', 'totem')", name=op.f("ck_ponto_atendimento_tipo")
        ),
        sa.CheckConstraint("length(qr_token) >= 22", name=op.f("ck_ponto_atendimento_qr_token")),
        sa.ForeignKeyConstraint(
            ["loja_id"],
            ["loja.id"],
            name=op.f("fk_ponto_atendimento_loja_id_loja"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ponto_atendimento")),
        sa.UniqueConstraint("loja_id", "id", name=op.f("uq_ponto_atendimento_loja_id_id")),
        sa.UniqueConstraint(
            "loja_id", "identificador", name=op.f("uq_ponto_atendimento_loja_id_identificador")
        ),
        sa.UniqueConstraint("qr_token", name=op.f("uq_ponto_atendimento_qr_token")),
    )
    op.create_table(
        "sessao",
        sa.Column("ponto_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="aberta", nullable=False),
        sa.Column("token_acesso", sa.String(length=64), nullable=False),
        sa.Column(
            "aberta_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("fechada_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "ultimo_movimento_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("alerta_inatividade_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("nome_cliente", sa.String(length=60), nullable=True),
        sa.Column("pessoas", sa.Integer(), nullable=True),
        sa.Column(
            "subtotal", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False
        ),
        sa.Column(
            "taxa_servico", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False
        ),
        sa.Column(
            "desconto", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False
        ),
        sa.Column("total", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False),
        sa.Column(
            "total_pago", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("loja_id", sa.UUID(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('aberta', 'conta_solicitada', 'fechada', 'cancelada')",
            name=op.f("ck_sessao_status"),
        ),
        sa.CheckConstraint(
            "pessoas IS NULL OR pessoas BETWEEN 1 AND 99", name=op.f("ck_sessao_pessoas")
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "ponto_id"],
            ["ponto_atendimento.loja_id", "ponto_atendimento.id"],
            name=op.f("fk_sessao_loja_id_ponto_id_ponto_atendimento"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_sessao_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessao")),
        sa.UniqueConstraint("loja_id", "id", name=op.f("uq_sessao_loja_id_id")),
        sa.UniqueConstraint("token_acesso", name=op.f("uq_sessao_token_acesso")),
    )
    op.create_index(
        "ix_sessao_loja_id_ponto_id_status",
        "sessao",
        ["loja_id", "ponto_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_sessao_loja_id_status_ultimo_movimento_em",
        "sessao",
        ["loja_id", "status", "ultimo_movimento_em"],
        unique=False,
    )
    op.create_table(
        "pedido",
        sa.Column("sessao_id", sa.UUID(), nullable=False),
        sa.Column("data_ref", sa.Date(), nullable=False),
        sa.Column("numero", sa.Integer(), nullable=False),
        sa.Column("origem", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("observacao", sa.String(length=300), nullable=True),
        sa.Column("total", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False),
        sa.Column("idempotency_key", sa.String(length=100), nullable=False),
        sa.Column("criado_por", sa.UUID(), nullable=True),
        sa.Column("dispositivo_hash", sa.String(length=64), nullable=True),
        sa.Column("confirmado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("loja_id", sa.UUID(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "origem IN ('qr', 'atendente', 'balcao')", name=op.f("ck_pedido_origem")
        ),
        sa.CheckConstraint(
            "status IN ('aguardando_confirmacao', 'recebido', 'em_preparo', 'pronto', 'entregue', 'cancelado')",
            name=op.f("ck_pedido_status"),
        ),
        sa.CheckConstraint("total >= 0", name=op.f("ck_pedido_total")),
        sa.ForeignKeyConstraint(
            ["criado_por"],
            ["usuario.id"],
            name=op.f("fk_pedido_criado_por_usuario"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "sessao_id"],
            ["sessao.loja_id", "sessao.id"],
            name=op.f("fk_pedido_loja_id_sessao_id_sessao"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_pedido_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pedido")),
        sa.UniqueConstraint(
            "loja_id", "data_ref", "numero", name=op.f("uq_pedido_loja_id_data_ref_numero")
        ),
        sa.UniqueConstraint("loja_id", "id", name=op.f("uq_pedido_loja_id_id")),
        sa.UniqueConstraint(
            "loja_id", "idempotency_key", name=op.f("uq_pedido_loja_id_idempotency_key")
        ),
    )
    op.create_index("ix_pedido_loja_id_sessao_id", "pedido", ["loja_id", "sessao_id"], unique=False)
    op.create_index(
        "ix_pedido_loja_id_status_criado_em",
        "pedido",
        ["loja_id", "status", "criado_em"],
        unique=False,
    )
    op.create_table(
        "pedido_item",
        sa.Column("pedido_id", sa.UUID(), nullable=False),
        sa.Column("produto_id", sa.UUID(), nullable=True),
        sa.Column("nome_snapshot", sa.String(length=120), nullable=False),
        sa.Column("quantidade", sa.Numeric(precision=12, scale=3), nullable=False),
        sa.Column("unidade", sa.String(length=2), server_default="un", nullable=False),
        sa.Column("preco_unitario_snapshot", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column(
            "adicionais_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("total", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False),
        sa.Column("observacao", sa.String(length=200), nullable=True),
        sa.Column("setor_preparo", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="normal", nullable=False),
        sa.Column("motivo_cancelamento", sa.String(length=200), nullable=True),
        sa.Column("cancelado_por", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("loja_id", sa.UUID(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("status IN ('normal', 'cancelado')", name=op.f("ck_pedido_item_status")),
        sa.CheckConstraint("quantidade > 0", name=op.f("ck_pedido_item_quantidade")),
        sa.ForeignKeyConstraint(
            ["cancelado_por"],
            ["usuario.id"],
            name=op.f("fk_pedido_item_cancelado_por_usuario"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "pedido_id"],
            ["pedido.loja_id", "pedido.id"],
            name=op.f("fk_pedido_item_loja_id_pedido_id_pedido"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "produto_id"],
            ["produto.loja_id", "produto.id"],
            name=op.f("fk_pedido_item_loja_id_produto_id_produto"),
            ondelete="SET NULL (produto_id)",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_pedido_item_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pedido_item")),
    )
    op.create_index(
        "ix_pedido_item_loja_id_pedido_id", "pedido_item", ["loja_id", "pedido_id"], unique=False
    )

    for tabela in TABELAS:
        habilitar_rls(op, tabela)


def downgrade() -> None:
    for tabela in TABELAS:
        desabilitar_rls(op, tabela)
    op.drop_index("ix_pedido_item_loja_id_pedido_id", table_name="pedido_item")
    op.drop_table("pedido_item")
    op.drop_index("ix_pedido_loja_id_status_criado_em", table_name="pedido")
    op.drop_index("ix_pedido_loja_id_sessao_id", table_name="pedido")
    op.drop_table("pedido")
    op.drop_index("ix_sessao_loja_id_status_ultimo_movimento_em", table_name="sessao")
    op.drop_index("ix_sessao_loja_id_ponto_id_status", table_name="sessao")
    op.drop_table("sessao")
    op.drop_table("ponto_atendimento")
    op.drop_table("contador_pedido")
