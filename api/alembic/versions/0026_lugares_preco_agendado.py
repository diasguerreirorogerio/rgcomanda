"""Lugares da mesa, preço agendado e quantas pessoas o prato serve

Revision ID: 0026
Revises: 0025
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ponto_atendimento", sa.Column("lugares", sa.Integer(), nullable=True))
    op.add_column("produto", sa.Column("serve_pessoas", sa.Integer(), nullable=True))
    op.add_column("produto", sa.Column("preco_agendado", sa.Numeric(12, 2), nullable=True))
    op.add_column("produto", sa.Column("preco_agendado_em", sa.Date(), nullable=True))
    op.create_check_constraint(
        "preco_agendado",
        "produto",
        "(preco_agendado IS NULL) = (preco_agendado_em IS NULL) "
        "AND (preco_agendado IS NULL OR preco_agendado >= 0)",
    )


def downgrade() -> None:
    op.drop_constraint("preco_agendado", "produto", type_="check")
    op.drop_column("produto", "preco_agendado_em")
    op.drop_column("produto", "preco_agendado")
    op.drop_column("produto", "serve_pessoas")
    op.drop_column("ponto_atendimento", "lugares")
