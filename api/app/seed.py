"""Seed de desenvolvimento: cria uma loja de exemplo (idempotente).

Uso: python -m app.seed
"""

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal, engine
from app.logs import configurar_logs
from app.models import Loja
from app.models.loja import CONFIG_PADRAO

log = logging.getLogger("app.seed")

LOJA_EXEMPLO = {
    "nome": "Padaria Pão Quente",
    "slug": "pao-quente",
    "telefone": "(11) 4000-0000",
    "endereco": "Rua das Flores, 123, São Paulo/SP",
    "cor_primaria": "#C2410C",
    "fuso": "America/Sao_Paulo",
    "plano": "free",
}


async def seed_loja_exemplo(db: AsyncSession) -> Loja:
    loja = await db.scalar(select(Loja).where(Loja.slug == LOJA_EXEMPLO["slug"]))
    if loja is None:
        loja = Loja(**LOJA_EXEMPLO, config=dict(CONFIG_PADRAO))
        db.add(loja)
        await db.flush()
        log.info("seed_loja_criada", extra={"loja_id": str(loja.id)})
    else:
        log.info("seed_loja_existente", extra={"loja_id": str(loja.id)})
    return loja


async def main() -> None:
    configurar_logs()
    async with SessionLocal() as db:
        await seed_loja_exemplo(db)
        await db.commit()
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
