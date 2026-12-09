"""cria tabela loja

Revision ID: 0001
Revises:
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "loja",
        sa.Column("nome", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=60), nullable=False),
        sa.Column("cnpj", sa.String(length=18), nullable=True),
        sa.Column("telefone", sa.String(length=20), nullable=True),
        sa.Column("endereco", sa.String(length=255), nullable=True),
        sa.Column("logo_url", sa.String(length=500), nullable=True),
        sa.Column("cor_primaria", sa.String(length=7), server_default="#C2410C", nullable=False),
        sa.Column("fuso", sa.String(length=40), server_default="America/Sao_Paulo", nullable=False),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("plano", sa.String(length=10), server_default="free", nullable=False),
        sa.Column(
            "config",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "atualizado_em",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("plano IN ('free', 'basico', 'pro')", name=op.f("ck_loja_plano")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loja")),
        sa.UniqueConstraint("slug", name=op.f("uq_loja_slug")),
    )


def downgrade() -> None:
    op.drop_table("loja")
