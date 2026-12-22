"""Item de cortesia e checklist de abertura e fechamento

Revision ID: 0023
Revises: 0022
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.rls import desabilitar_rls, habilitar_rls

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("pedido_item", sa.Column("cortesia_valor", sa.Numeric(12, 2), nullable=True))
    op.add_column("pedido_item", sa.Column("cortesia_motivo", sa.String(200), nullable=True))
    op.add_column(
        "pedido_item", sa.Column("cortesia_em", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("pedido_item", sa.Column("cortesia_por", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_pedido_item_cortesia_por_usuario"),
        "pedido_item",
        "usuario",
        ["cortesia_por"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_table(
        "checklist_marca",
        sa.Column("dia", sa.Date(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("usuario_id", sa.UUID(), nullable=True),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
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
            ["loja_id"],
            ["loja.id"],
            name=op.f("fk_checklist_marca_loja_id_loja"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["usuario_id"],
            ["usuario.id"],
            name=op.f("fk_checklist_marca_usuario_id_usuario"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_checklist_marca")),
        sa.UniqueConstraint(
            "loja_id", "dia", "item_id", name=op.f("uq_checklist_marca_loja_id_dia_item_id")
        ),
    )
    habilitar_rls(op, "checklist_marca")


def downgrade() -> None:
    desabilitar_rls(op, "checklist_marca")
    op.drop_table("checklist_marca")
    op.drop_constraint(
        op.f("fk_pedido_item_cortesia_por_usuario"), "pedido_item", type_="foreignkey"
    )
    for coluna in ("cortesia_por", "cortesia_em", "cortesia_motivo", "cortesia_valor"):
        op.drop_column("pedido_item", coluna)
