"""Quem pediu, pedido urgente e produto só da equipe

Revision ID: 0027
Revises: 0026
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("pedido", sa.Column("nome_cliente", sa.String(60), nullable=True))
    op.add_column(
        "pedido",
        sa.Column("urgente", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "produto",
        sa.Column("so_equipe", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("produto", "so_equipe")
    op.drop_column("pedido", "urgente")
    op.drop_column("pedido", "nome_cliente")
