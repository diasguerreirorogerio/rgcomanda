from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Loja
from app.seed import LOJA_EXEMPLO, seed_loja_exemplo


async def test_seed_cria_loja_exemplo_idempotente(db: AsyncSession) -> None:
    primeira = await seed_loja_exemplo(db)
    segunda = await seed_loja_exemplo(db)
    assert primeira.id == segunda.id
    total = await db.scalar(
        select(func.count()).select_from(Loja).where(Loja.slug == LOJA_EXEMPLO["slug"])
    )
    assert total == 1
    await db.refresh(primeira)
    assert primeira.ativo is True
    assert primeira.plano == "free"
    assert primeira.fuso == "America/Sao_Paulo"
    assert primeira.config["exigir_confirmacao_primeiro_pedido"] is False


async def test_seed_pontos_idempotente(db: AsyncSession) -> None:
    from app.seed import seed_pontos_exemplo

    loja = await seed_loja_exemplo(db)
    assert await seed_pontos_exemplo(db, loja) == 11
    await db.commit()
    assert await seed_pontos_exemplo(db, loja) == 0
