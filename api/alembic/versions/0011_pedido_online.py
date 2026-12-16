"""pedido online: retirada e entrega

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-15 22:09:27.479958
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _trocar(tabela: str, coluna: str, valores: tuple[str, ...]) -> None:
    nome = op.f(f"ck_{tabela}_{coluna}")
    op.drop_constraint(nome, tabela, type_="check")
    lista = ", ".join(f"'{v}'" for v in valores)
    op.create_check_constraint(nome, tabela, f"{coluna} IN ({lista})")


def upgrade() -> None:
    op.add_column(
        "sessao",
        sa.Column(
            "taxa_entrega", sa.Numeric(precision=12, scale=2), server_default="0", nullable=False
        ),
    )
    op.add_column(
        "sessao", sa.Column("entrega", postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )
    _trocar("ponto_atendimento", "tipo", ("mesa", "balcao", "totem", "online"))
    _trocar("pedido", "origem", ("qr", "atendente", "balcao", "online"))


def downgrade() -> None:
    op.execute("DELETE FROM ponto_atendimento WHERE tipo = 'online'")
    op.execute("UPDATE pedido SET origem = 'qr' WHERE origem = 'online'")
    _trocar("ponto_atendimento", "tipo", ("mesa", "balcao", "totem"))
    _trocar("pedido", "origem", ("qr", "atendente", "balcao"))
    op.drop_column("sessao", "entrega")
    op.drop_column("sessao", "taxa_entrega")
