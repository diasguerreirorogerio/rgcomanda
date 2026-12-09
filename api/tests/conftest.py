"""Fixtures de teste.

Usa um banco separado (`TEST_DATABASE_URL`, padrão `rgcomanda_test`), recriado
do zero via Alembic a cada execução da suíte.
"""

import os

os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://rgcomanda:rgcomanda@localhost:5432/rgcomanda_test",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
import tempfile  # noqa: E402

os.environ["STORAGE_PATH"] = tempfile.mkdtemp(prefix="rgcomanda-uploads-")
os.environ["JWT_SECRET"] = "segredo-de-teste-com-pelo-menos-32-bytes"

from collections.abc import AsyncIterator  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.models import Base  # noqa: E402
from app.redis import get_redis  # noqa: E402

API_DIR = Path(__file__).resolve().parent.parent


def _alembic_cfg() -> Config:
    return Config(str(API_DIR / "alembic.ini"))


@pytest.fixture(scope="session", autouse=True)
async def banco_migrado() -> AsyncIterator[None]:
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    async with engine.connect() as conn:
        await conn.run_sync(lambda c: _upgrade(c))
        await conn.commit()
    yield
    await engine.dispose()


def _upgrade(connection) -> None:  # type: ignore[no-untyped-def]
    cfg = _alembic_cfg()
    cfg.attributes["connection"] = connection
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
async def limpar_estado(banco_migrado: None) -> None:
    """Cada teste começa com banco vazio e Redis de teste limpo."""
    tabelas = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tabelas} CASCADE"))
    await get_redis().flushdb()


@pytest.fixture
async def db() -> AsyncIterator[AsyncSession]:
    """Sessão "de sistema" (sem RLS) para preparar dados dos testes."""
    async with SessionLocal() as session:
        yield session
        await session.rollback()


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
