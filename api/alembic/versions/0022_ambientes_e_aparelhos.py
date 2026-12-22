"""Ambiente do ponto (salão, varanda) e aparelho do login

Revision ID: 0022
Revises: 0021
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("ponto_atendimento", sa.Column("ambiente", sa.String(40), nullable=True))
    op.add_column("refresh_token", sa.Column("aparelho", sa.String(60), nullable=True))


def downgrade() -> None:
    op.drop_column("refresh_token", "aparelho")
    op.drop_column("ponto_atendimento", "ambiente")
