from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db import engine
from app.models import Base


async def test_modelos_e_migracoes_em_sincronia() -> None:
    """Falha se alguém alterar um modelo sem gerar a migration correspondente."""

    def _diff(conn):  # type: ignore[no-untyped-def]
        return compare_metadata(MigrationContext.configure(conn), Base.metadata)

    async with engine.connect() as conn:
        diff = await conn.run_sync(_diff)
    assert diff == []
