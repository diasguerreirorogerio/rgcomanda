"""Seed inicial (idempotente).

- Superadmin da plataforma, se `SUPERADMIN_EMAIL` e `SUPERADMIN_SENHA` estiverem definidos.
- Em `APP_ENV=dev`: loja de exemplo com um usuário por perfil (senha `SENHA_DEV`).

Uso: python -m app.seed
"""

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal, engine
from app.logs import configurar_logs
from app.models import Loja, PontoAtendimento, Usuario
from app.models.loja import CONFIG_PADRAO
from app.security import SENHA_EXEMPLO, hash_senha
from app.services.cardapio import invalidar_cache
from app.services.cardapio_exemplo import criar_cardapio_exemplo
from app.services.qrcodes import gerar_qr_token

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

# Só para desenvolvimento local; nunca criado fora de APP_ENV=dev.
SENHA_DEV = SENHA_EXEMPLO
USUARIOS_EXEMPLO = [
    ("Dona Maria", "dono@paoquente.dev.br", "dono"),
    ("Gerson Gerente", "gerente@paoquente.dev.br", "gerente"),
    ("Carla Caixa", "caixa@paoquente.dev.br", "caixa"),
    ("Antônio Atendente", "atendente@paoquente.dev.br", "atendente"),
    ("Cida Cozinha", "cozinha@paoquente.dev.br", "cozinha"),
]


async def seed_loja_exemplo(db: AsyncSession) -> Loja:
    loja = await db.scalar(select(Loja).where(Loja.slug == LOJA_EXEMPLO["slug"]))
    if loja is None:
        loja = Loja(**LOJA_EXEMPLO, config=dict(CONFIG_PADRAO))
        db.add(loja)
        await db.flush()
        log.info("seed_loja_criada", extra={"loja_id": str(loja.id)})
    return loja


async def seed_usuarios_exemplo(db: AsyncSession, loja: Loja) -> None:
    for nome, email, perfil in USUARIOS_EXEMPLO:
        existe = await db.scalar(
            select(Usuario.id).where(Usuario.loja_id == loja.id, Usuario.email == email)
        )
        if existe is None:
            db.add(
                Usuario(
                    loja_id=loja.id,
                    nome=nome,
                    email=email,
                    senha_hash=hash_senha(SENHA_DEV),
                    perfil=perfil,
                )
            )
    await db.flush()


async def seed_pontos_exemplo(db: AsyncSession, loja: Loja) -> int:
    """Mesas 01 a 10 e um balcão, se a loja ainda não tiver pontos."""
    if await db.scalar(select(PontoAtendimento.id).where(PontoAtendimento.loja_id == loja.id)):
        return 0
    nomes = [("mesa", f"Mesa {n:02d}") for n in range(1, 11)] + [("balcao", "Balcão")]
    db.add_all(
        PontoAtendimento(loja_id=loja.id, tipo=t, identificador=i, qr_token=gerar_qr_token())
        for t, i in nomes
    )
    await db.flush()
    return len(nomes)


async def seed_superadmin(db: AsyncSession, email: str, senha: str) -> Usuario:
    email = email.strip().lower()
    usuario = await db.scalar(
        select(Usuario).where(Usuario.loja_id.is_(None), Usuario.email == email)
    )
    if usuario is None:
        usuario = Usuario(
            loja_id=None,
            nome="Superadmin",
            email=email,
            senha_hash=hash_senha(senha),
            perfil="superadmin",
        )
        db.add(usuario)
        await db.flush()
        log.info("seed_superadmin_criado")
    return usuario


async def main() -> None:
    s = get_settings()
    configurar_logs(s.log_level)
    async with SessionLocal() as db:
        if s.superadmin_email and s.superadmin_senha:
            await seed_superadmin(db, s.superadmin_email, s.superadmin_senha)
        if s.is_dev:
            loja = await seed_loja_exemplo(db)
            await seed_usuarios_exemplo(db, loja)
            if await criar_cardapio_exemplo(db, loja.id):
                log.info("seed_cardapio_criado", extra={"loja_id": str(loja.id)})
            if await seed_pontos_exemplo(db, loja):
                log.info("seed_pontos_criados", extra={"loja_id": str(loja.id)})
        await db.commit()
        if s.is_dev:
            await invalidar_cache(loja.id)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
