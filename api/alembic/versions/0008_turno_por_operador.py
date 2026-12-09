"""caixa: um turno aberto por operador e movimento de estorno

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-10
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_index("uq_caixa_turno_loja_id_aberto", table_name="caixa_turno")
    op.create_index(
        "uq_caixa_turno_loja_id_aberto_por_aberto",
        "caixa_turno",
        ["loja_id", "aberto_por"],
        unique=True,
        postgresql_where=sa.text("status = 'aberto'"),
    )
    op.drop_constraint(op.f("ck_movimento_caixa_tipo"), "movimento_caixa", type_="check")
    op.create_check_constraint(
        op.f("ck_movimento_caixa_tipo"),
        "movimento_caixa",
        "tipo IN ('sangria', 'suprimento', 'estorno')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM movimento_caixa WHERE tipo = 'estorno'")
    op.drop_constraint(op.f("ck_movimento_caixa_tipo"), "movimento_caixa", type_="check")
    op.create_check_constraint(
        op.f("ck_movimento_caixa_tipo"), "movimento_caixa", "tipo IN ('sangria', 'suprimento')"
    )
    op.drop_index("uq_caixa_turno_loja_id_aberto_por_aberto", table_name="caixa_turno")
    op.create_index(
        "uq_caixa_turno_loja_id_aberto",
        "caixa_turno",
        ["loja_id"],
        unique=True,
        postgresql_where=sa.text("status = 'aberto'"),
    )
