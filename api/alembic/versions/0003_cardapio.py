"""cardapio

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.rls import desabilitar_rls, habilitar_rls

TABELAS = (
    "categoria",
    "produto",
    "grupo_adicional",
    "opcao_adicional",
    "produto_grupo_adicional",
    "sugestao",
)

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "categoria",
        sa.Column("nome", sa.String(length=80), nullable=False),
        sa.Column("ordem", sa.Integer(), server_default="0", nullable=False),
        sa.Column("ativo", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("horario_disponivel", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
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
            ["loja_id"], ["loja.id"], name=op.f("fk_categoria_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_categoria")),
        sa.UniqueConstraint("loja_id", "id", name=op.f("uq_categoria_loja_id_id")),
    )
    op.create_index("ix_categoria_loja_id_ordem", "categoria", ["loja_id", "ordem"], unique=False)
    op.create_table(
        "grupo_adicional",
        sa.Column("nome", sa.String(length=80), nullable=False),
        sa.Column("min_escolhas", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_escolhas", sa.Integer(), server_default="1", nullable=False),
        sa.Column("obrigatorio", sa.Boolean(), server_default=sa.text("false"), nullable=False),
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
            "max_escolhas >= 1 AND max_escolhas >= min_escolhas",
            name=op.f("ck_grupo_adicional_max"),
        ),
        sa.CheckConstraint("min_escolhas >= 0", name=op.f("ck_grupo_adicional_min")),
        sa.CheckConstraint(
            "obrigatorio = (min_escolhas >= 1)", name=op.f("ck_grupo_adicional_obrigatorio")
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"],
            ["loja.id"],
            name=op.f("fk_grupo_adicional_loja_id_loja"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grupo_adicional")),
        sa.UniqueConstraint("loja_id", "id", name=op.f("uq_grupo_adicional_loja_id_id")),
    )
    op.create_index(
        "ix_grupo_adicional_loja_id_nome", "grupo_adicional", ["loja_id", "nome"], unique=False
    )
    op.create_table(
        "opcao_adicional",
        sa.Column("grupo_id", sa.UUID(), nullable=False),
        sa.Column("nome", sa.String(length=80), nullable=False),
        sa.Column(
            "preco_extra", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False
        ),
        sa.Column("disponivel", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("ordem", sa.Integer(), server_default="0", nullable=False),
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
        sa.CheckConstraint("preco_extra >= 0", name=op.f("ck_opcao_adicional_preco_extra")),
        sa.ForeignKeyConstraint(
            ["loja_id", "grupo_id"],
            ["grupo_adicional.loja_id", "grupo_adicional.id"],
            name=op.f("fk_opcao_adicional_loja_id_grupo_id_grupo_adicional"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"],
            ["loja.id"],
            name=op.f("fk_opcao_adicional_loja_id_loja"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opcao_adicional")),
        sa.UniqueConstraint("loja_id", "id", name=op.f("uq_opcao_adicional_loja_id_id")),
    )
    op.create_index(
        "ix_opcao_adicional_loja_id_grupo_id_ordem",
        "opcao_adicional",
        ["loja_id", "grupo_id", "ordem"],
        unique=False,
    )
    op.create_table(
        "produto",
        sa.Column("categoria_id", sa.UUID(), nullable=False),
        sa.Column("nome", sa.String(length=120), nullable=False),
        sa.Column("descricao", sa.Text(), nullable=True),
        sa.Column("preco", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("unidade", sa.String(length=2), server_default="un", nullable=False),
        sa.Column("foto_url", sa.String(length=500), nullable=True),
        sa.Column("foto_thumb_url", sa.String(length=500), nullable=True),
        sa.Column("setor_preparo", sa.String(length=10), server_default="cozinha", nullable=False),
        sa.Column("disponivel", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("destaque", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("ordem", sa.Integer(), server_default="0", nullable=False),
        sa.Column("codigo", sa.String(length=30), nullable=True),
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
            "setor_preparo IN ('cozinha', 'chapa', 'bar', 'balcao', 'nenhum')",
            name=op.f("ck_produto_setor"),
        ),
        sa.CheckConstraint("unidade IN ('un', 'kg')", name=op.f("ck_produto_unidade")),
        sa.CheckConstraint("preco >= 0", name=op.f("ck_produto_preco")),
        sa.ForeignKeyConstraint(
            ["loja_id", "categoria_id"],
            ["categoria.loja_id", "categoria.id"],
            name=op.f("fk_produto_loja_id_categoria_id_categoria"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_produto_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_produto")),
        sa.UniqueConstraint("loja_id", "id", name=op.f("uq_produto_loja_id_id")),
    )
    op.create_index(
        "ix_produto_loja_id_categoria_id_ordem",
        "produto",
        ["loja_id", "categoria_id", "ordem"],
        unique=False,
    )
    op.create_index(
        "uq_produto_loja_id_codigo",
        "produto",
        ["loja_id", "codigo"],
        unique=True,
        postgresql_where=sa.text("codigo IS NOT NULL"),
    )
    op.create_table(
        "produto_grupo_adicional",
        sa.Column("produto_id", sa.UUID(), nullable=False),
        sa.Column("grupo_id", sa.UUID(), nullable=False),
        sa.Column("ordem", sa.Integer(), server_default="0", nullable=False),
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
            ["loja_id", "grupo_id"],
            ["grupo_adicional.loja_id", "grupo_adicional.id"],
            name=op.f("fk_produto_grupo_adicional_loja_id_grupo_id_grupo_adicional"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "produto_id"],
            ["produto.loja_id", "produto.id"],
            name=op.f("fk_produto_grupo_adicional_loja_id_produto_id_produto"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"],
            ["loja.id"],
            name=op.f("fk_produto_grupo_adicional_loja_id_loja"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_produto_grupo_adicional")),
        sa.UniqueConstraint(
            "loja_id",
            "produto_id",
            "grupo_id",
            name=op.f("uq_produto_grupo_adicional_loja_id_produto_id_grupo_id"),
        ),
    )
    op.create_index(
        "ix_produto_grupo_adicional_loja_id_grupo_id",
        "produto_grupo_adicional",
        ["loja_id", "grupo_id"],
        unique=False,
    )
    op.create_table(
        "sugestao",
        sa.Column("produto_id", sa.UUID(), nullable=False),
        sa.Column("produto_sugerido_id", sa.UUID(), nullable=False),
        sa.Column("ordem", sa.Integer(), server_default="0", nullable=False),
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
            "produto_id <> produto_sugerido_id", name=op.f("ck_sugestao_nao_sugere_a_si")
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "produto_id"],
            ["produto.loja_id", "produto.id"],
            name=op.f("fk_sugestao_loja_id_produto_id_produto"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "produto_sugerido_id"],
            ["produto.loja_id", "produto.id"],
            name=op.f("fk_sugestao_loja_id_produto_sugerido_id_produto"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_sugestao_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sugestao")),
        sa.UniqueConstraint(
            "loja_id",
            "produto_id",
            "produto_sugerido_id",
            name=op.f("uq_sugestao_loja_id_produto_id_produto_sugerido_id"),
        ),
    )

    for tabela in TABELAS:
        habilitar_rls(op, tabela)


def downgrade() -> None:
    for tabela in TABELAS:
        desabilitar_rls(op, tabela)
    op.drop_table("sugestao")
    op.drop_index(
        "ix_produto_grupo_adicional_loja_id_grupo_id", table_name="produto_grupo_adicional"
    )
    op.drop_table("produto_grupo_adicional")
    op.drop_index(
        "uq_produto_loja_id_codigo",
        table_name="produto",
        postgresql_where=sa.text("codigo IS NOT NULL"),
    )
    op.drop_index("ix_produto_loja_id_categoria_id_ordem", table_name="produto")
    op.drop_table("produto")
    op.drop_index("ix_opcao_adicional_loja_id_grupo_id_ordem", table_name="opcao_adicional")
    op.drop_table("opcao_adicional")
    op.drop_index("ix_grupo_adicional_loja_id_nome", table_name="grupo_adicional")
    op.drop_table("grupo_adicional")
    op.drop_index("ix_categoria_loja_id_ordem", table_name="categoria")
    op.drop_table("categoria")
