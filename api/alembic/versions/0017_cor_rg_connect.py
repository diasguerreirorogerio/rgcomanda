"""cor padrão da loja passa a ser o azul do RG Connect

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-19 00:30:00

A cor padrão antiga (#C2410C, laranja) nunca foi escolhida pela loja: nenhuma
tela permite trocá-la. Por isso as lojas que ainda têm exatamente essa cor
passam para o azul do RG Connect; uma cor diferente, definida pela API, fica
como está.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ANTIGA = "#C2410C"
NOVA = "#1F6FEB"


def upgrade() -> None:
    op.alter_column("loja", "cor_primaria", server_default=NOVA)
    op.execute(f"UPDATE loja SET cor_primaria = '{NOVA}' WHERE upper(cor_primaria) = '{ANTIGA}'")


def downgrade() -> None:
    op.execute(f"UPDATE loja SET cor_primaria = '{ANTIGA}' WHERE upper(cor_primaria) = '{NOVA}'")
    op.alter_column("loja", "cor_primaria", server_default=ANTIGA)
