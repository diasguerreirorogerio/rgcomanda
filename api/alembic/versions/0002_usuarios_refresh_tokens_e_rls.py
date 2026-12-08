"""usuarios, refresh tokens e RLS

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.rls import criar_papel_rls, desabilitar_rls, habilitar_rls

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "usuario",
        sa.Column("loja_id", sa.UUID(), nullable=True),
        sa.Column("nome", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("senha_hash", sa.String(length=255), nullable=False),
        sa.Column("perfil", sa.String(length=12), nullable=False),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("ultimo_login", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "(perfil = 'superadmin') = (loja_id IS NULL)",
            name=op.f("ck_usuario_superadmin_sem_loja"),
        ),
        sa.CheckConstraint(
            "perfil IN ('superadmin', 'dono', 'gerente', 'caixa', 'atendente', 'cozinha')",
            name=op.f("ck_usuario_perfil"),
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_usuario_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_usuario")),
        sa.UniqueConstraint("loja_id", "email", name=op.f("uq_usuario_loja_id_email")),
    )
    op.create_index(
        "uq_usuario_email_superadmin",
        "usuario",
        ["email"],
        unique=True,
        postgresql_where=sa.text("loja_id IS NULL"),
    )
    op.create_table(
        "refresh_token",
        sa.Column("usuario_id", sa.UUID(), nullable=False),
        sa.Column("familia", sa.UUID(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "criado_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=False),
        sa.Column("usado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revogado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["usuario_id"],
            ["usuario.id"],
            name=op.f("fk_refresh_token_usuario_id_usuario"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_refresh_token")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_refresh_token_token_hash")),
    )
    op.create_index(op.f("ix_refresh_token_familia"), "refresh_token", ["familia"], unique=False)
    op.create_index("ix_refresh_token_usuario_id", "refresh_token", ["usuario_id"], unique=False)

    criar_papel_rls(op)
    habilitar_rls(op, "loja", coluna="id")
    habilitar_rls(op, "usuario")


def downgrade() -> None:
    desabilitar_rls(op, "usuario")
    desabilitar_rls(op, "loja")
    op.drop_index("ix_refresh_token_usuario_id", table_name="refresh_token")
    op.drop_index(op.f("ix_refresh_token_familia"), table_name="refresh_token")
    op.drop_table("refresh_token")
    op.drop_index(
        "uq_usuario_email_superadmin",
        table_name="usuario",
        postgresql_where=sa.text("loja_id IS NULL"),
    )
    op.drop_table("usuario")
