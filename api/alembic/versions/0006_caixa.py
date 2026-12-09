"""caixa: turnos, movimentos e pagamentos

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.rls import desabilitar_rls, habilitar_rls

TABELAS = ("caixa_turno", "movimento_caixa", "pagamento")

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "caixa_turno",
        sa.Column("aberto_por", sa.UUID(), nullable=True),
        sa.Column(
            "aberto_em", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("valor_abertura", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("fechado_por", sa.UUID(), nullable=True),
        sa.Column("fechado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valor_contado", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("diferenca", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("resumo", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=10), server_default="aberto", nullable=False),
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
        sa.CheckConstraint("status IN ('aberto', 'fechado')", name=op.f("ck_caixa_turno_status")),
        sa.CheckConstraint("valor_abertura >= 0", name=op.f("ck_caixa_turno_valor_abertura")),
        sa.ForeignKeyConstraint(
            ["aberto_por"],
            ["usuario.id"],
            name=op.f("fk_caixa_turno_aberto_por_usuario"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["fechado_por"],
            ["usuario.id"],
            name=op.f("fk_caixa_turno_fechado_por_usuario"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_caixa_turno_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_caixa_turno")),
        sa.UniqueConstraint("loja_id", "id", name=op.f("uq_caixa_turno_loja_id_id")),
    )
    op.create_index(
        "ix_caixa_turno_loja_id_aberto_em", "caixa_turno", ["loja_id", "aberto_em"], unique=False
    )
    op.create_index(
        "uq_caixa_turno_loja_id_aberto",
        "caixa_turno",
        ["loja_id"],
        unique=True,
        postgresql_where=sa.text("status = 'aberto'"),
    )
    op.create_table(
        "movimento_caixa",
        sa.Column("turno_id", sa.UUID(), nullable=False),
        sa.Column("tipo", sa.String(length=12), nullable=False),
        sa.Column("valor", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("motivo", sa.String(length=200), nullable=False),
        sa.Column("usuario_id", sa.UUID(), nullable=True),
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
            "tipo IN ('sangria', 'suprimento')", name=op.f("ck_movimento_caixa_tipo")
        ),
        sa.CheckConstraint("valor > 0", name=op.f("ck_movimento_caixa_valor")),
        sa.ForeignKeyConstraint(
            ["loja_id", "turno_id"],
            ["caixa_turno.loja_id", "caixa_turno.id"],
            name=op.f("fk_movimento_caixa_loja_id_turno_id_caixa_turno"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"],
            ["loja.id"],
            name=op.f("fk_movimento_caixa_loja_id_loja"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"],
            ["usuario.id"],
            name=op.f("fk_movimento_caixa_usuario_id_usuario"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_movimento_caixa")),
    )
    op.create_index(
        "ix_movimento_caixa_loja_id_turno_id",
        "movimento_caixa",
        ["loja_id", "turno_id"],
        unique=False,
    )
    op.create_table(
        "pagamento",
        sa.Column("sessao_id", sa.UUID(), nullable=False),
        sa.Column("turno_id", sa.UUID(), nullable=True),
        sa.Column("metodo", sa.String(length=12), nullable=False),
        sa.Column("valor", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("recebido", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("troco", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=10), server_default="pendente", nullable=False),
        sa.Column("descricao", sa.String(length=200), nullable=True),
        sa.Column("psp", sa.String(length=30), nullable=True),
        sa.Column("txid", sa.String(length=35), nullable=True),
        sa.Column("copia_cola", sa.String(length=512), nullable=True),
        sa.Column("qr_base64", sa.String(), nullable=True),
        sa.Column("expira_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pago_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payload_webhook", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("registrado_por", sa.UUID(), nullable=True),
        sa.Column("estornado_em", sa.DateTime(timezone=True), nullable=True),
        sa.Column("estornado_por", sa.UUID(), nullable=True),
        sa.Column("motivo_estorno", sa.String(length=200), nullable=True),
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
            "metodo IN ('pix_online', 'pix_balcao', 'dinheiro', 'credito', 'debito', 'voucher', 'outro')",
            name=op.f("ck_pagamento_metodo"),
        ),
        sa.CheckConstraint(
            "status IN ('pendente', 'pago', 'expirado', 'estornado', 'falhou')",
            name=op.f("ck_pagamento_status"),
        ),
        sa.CheckConstraint("troco >= 0", name=op.f("ck_pagamento_troco")),
        sa.CheckConstraint("valor > 0", name=op.f("ck_pagamento_valor")),
        sa.ForeignKeyConstraint(
            ["estornado_por"],
            ["usuario.id"],
            name=op.f("fk_pagamento_estornado_por_usuario"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "sessao_id"],
            ["sessao.loja_id", "sessao.id"],
            name=op.f("fk_pagamento_loja_id_sessao_id_sessao"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id", "turno_id"],
            ["caixa_turno.loja_id", "caixa_turno.id"],
            name=op.f("fk_pagamento_loja_id_turno_id_caixa_turno"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["loja_id"], ["loja.id"], name=op.f("fk_pagamento_loja_id_loja"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["registrado_por"],
            ["usuario.id"],
            name=op.f("fk_pagamento_registrado_por_usuario"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pagamento")),
        sa.UniqueConstraint("txid", name=op.f("uq_pagamento_txid")),
    )
    op.create_index(
        "ix_pagamento_loja_id_sessao_id", "pagamento", ["loja_id", "sessao_id"], unique=False
    )
    op.create_index(
        "ix_pagamento_loja_id_turno_id", "pagamento", ["loja_id", "turno_id"], unique=False
    )
    op.add_column(
        "sessao",
        sa.Column("cobrar_taxa", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column("sessao", sa.Column("fechada_por", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_sessao_fechada_por_usuario"),
        "sessao",
        "usuario",
        ["fechada_por"],
        ["id"],
        ondelete="SET NULL",
    )
    for tabela in TABELAS:
        habilitar_rls(op, tabela)


def downgrade() -> None:
    for tabela in TABELAS:
        desabilitar_rls(op, tabela)
    op.drop_constraint(op.f("fk_sessao_fechada_por_usuario"), "sessao", type_="foreignkey")
    op.drop_column("sessao", "fechada_por")
    op.drop_column("sessao", "cobrar_taxa")
    op.drop_index("ix_pagamento_loja_id_turno_id", table_name="pagamento")
    op.drop_index("ix_pagamento_loja_id_sessao_id", table_name="pagamento")
    op.drop_table("pagamento")
    op.drop_index("ix_movimento_caixa_loja_id_turno_id", table_name="movimento_caixa")
    op.drop_table("movimento_caixa")
    op.drop_index(
        "uq_caixa_turno_loja_id_aberto",
        table_name="caixa_turno",
        postgresql_where=sa.text("status = 'aberto'"),
    )
    op.drop_index("ix_caixa_turno_loja_id_aberto_em", table_name="caixa_turno")
    op.drop_table("caixa_turno")
