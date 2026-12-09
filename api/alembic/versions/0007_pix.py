"""pix

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ANTIGOS = ("aguardando_confirmacao", "recebido", "em_preparo", "pronto", "entregue", "cancelado")
STATUS_ANTIGO = ", ".join(f"'{s}'" for s in _ANTIGOS)
STATUS_NOVO = ", ".join(f"'{s}'" for s in ("aguardando_pagamento", *_ANTIGOS))


def upgrade() -> None:
    op.add_column("pagamento", sa.Column("pedido_id", sa.UUID(), nullable=True))
    op.create_index("ix_pagamento_loja_id_status", "pagamento", ["loja_id", "status"], unique=False)
    op.create_foreign_key(
        op.f("fk_pagamento_loja_id_pedido_id_pedido"),
        "pagamento",
        "pedido",
        ["loja_id", "pedido_id"],
        ["loja_id", "id"],
        ondelete="SET NULL (pedido_id)",
    )
    # Pagamento antecipado: o pedido espera o Pix antes de ir para a cozinha.
    op.drop_constraint(op.f("ck_pedido_status"), "pedido", type_="check")
    op.create_check_constraint("status", "pedido", f"status IN ({STATUS_NOVO})")


def downgrade() -> None:
    op.execute("UPDATE pedido SET status = 'cancelado' WHERE status = 'aguardando_pagamento'")
    op.drop_constraint(op.f("ck_pedido_status"), "pedido", type_="check")
    op.create_check_constraint("status", "pedido", f"status IN ({STATUS_ANTIGO})")
    op.drop_constraint(
        op.f("fk_pagamento_loja_id_pedido_id_pedido"), "pagamento", type_="foreignkey"
    )
    op.drop_index("ix_pagamento_loja_id_status", table_name="pagamento")
    op.drop_column("pagamento", "pedido_id")
