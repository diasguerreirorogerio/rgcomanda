"""tempo real: chamados, eventos e marcos do pedido

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.rls import RLS_ROLE, desabilitar_rls, habilitar_rls

TABELAS = ("evento", "chamado")

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "evento",
        sa.Column("tipo", sa.String(length=40), nullable=False),
        sa.Column("ref_tabela", sa.String(length=40), nullable=True),
        sa.Column("ref_id", sa.UUID(), nullable=True),
        sa.Column("usuario_id", sa.UUID(), nullable=True),
        sa.Column(
            "dados",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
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
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_evento_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"],
            ["usuario.id"],
            name=op.f("fk_evento_usuario_id_usuario"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_evento")),
    )
    op.create_index("ix_evento_loja_id_criado_em", "evento", ["loja_id", "criado_em"], unique=False)
    op.create_index("ix_evento_loja_id_ref_id", "evento", ["loja_id", "ref_id"], unique=False)
    op.create_table(
        "chamado",
        sa.Column("sessao_id", sa.UUID(), nullable=False),
        sa.Column("tipo", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="aberto", nullable=False),
        sa.Column("atendido_por", sa.UUID(), nullable=True),
        sa.Column("atendido_em", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("status IN ('aberto', 'atendido')", name=op.f("ck_chamado_status")),
        sa.CheckConstraint("tipo IN ('garcom', 'conta')", name=op.f("ck_chamado_tipo")),
        sa.ForeignKeyConstraint(
            ["atendido_por"],
            ["usuario.id"],
            name=op.f("fk_chamado_atendido_por_usuario"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "sessao_id"],
            ["sessao.loja_id", "sessao.id"],
            name=op.f("fk_chamado_loja_id_sessao_id_sessao"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_chamado_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chamado")),
    )
    op.create_index("ix_chamado_loja_id_status", "chamado", ["loja_id", "status"], unique=False)
    op.add_column("pedido", sa.Column("preparo_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pedido", sa.Column("pronto_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pedido", sa.Column("entregue_em", sa.DateTime(timezone=True), nullable=True))
    op.add_column("pedido", sa.Column("cancelado_em", sa.DateTime(timezone=True), nullable=True))
    for tabela in TABELAS:
        habilitar_rls(op, tabela)
    # Evento é append-only para a API.
    op.execute(f"REVOKE UPDATE, DELETE ON evento FROM {RLS_ROLE}")
    # Pedidos que já nasceram prontos (sem preparo) ganham o marco.
    op.execute("UPDATE pedido SET pronto_em = criado_em WHERE status = 'pronto'")


def downgrade() -> None:
    for tabela in TABELAS:
        desabilitar_rls(op, tabela)
    op.drop_column("pedido", "cancelado_em")
    op.drop_column("pedido", "entregue_em")
    op.drop_column("pedido", "pronto_em")
    op.drop_column("pedido", "preparo_em")
    op.drop_index("ix_chamado_loja_id_status", table_name="chamado")
    op.drop_table("chamado")
    op.drop_index("ix_evento_loja_id_ref_id", table_name="evento")
    op.drop_index("ix_evento_loja_id_criado_em", table_name="evento")
    op.drop_table("evento")
