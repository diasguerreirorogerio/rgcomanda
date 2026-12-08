"""Helpers para criar dados de teste."""

import uuid

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Loja, Usuario
from app.models.loja import CONFIG_PADRAO
from app.security import hash_senha

SENHA = "senha-forte-123"


async def criar_loja(db: AsyncSession, slug: str | None = None, **extra) -> Loja:  # type: ignore[no-untyped-def]
    slug = slug or f"loja-{uuid.uuid4().hex[:8]}"
    loja = Loja(nome=f"Loja {slug}", slug=slug, config=dict(CONFIG_PADRAO), **extra)
    db.add(loja)
    await db.commit()
    return loja


async def criar_usuario(
    db: AsyncSession,
    loja: Loja | None,
    perfil: str = "dono",
    email: str | None = None,
    senha: str = SENHA,
    ativo: bool = True,
) -> Usuario:
    usuario = Usuario(
        loja_id=loja.id if loja else None,
        nome=f"Usuário {perfil}",
        email=(email or f"{perfil}-{uuid.uuid4().hex[:6]}@teste.com.br").lower(),
        senha_hash=hash_senha(senha),
        perfil=perfil,
        ativo=ativo,
    )
    db.add(usuario)
    await db.commit()
    return usuario


async def logar(
    client: AsyncClient, loja: Loja | None, usuario: Usuario, senha: str = SENHA
) -> dict[str, str]:
    """Faz login e devolve o header Authorization."""
    corpo = {"email": usuario.email, "senha": senha}
    if loja is not None:
        corpo["loja"] = loja.slug
    r = await client.post("/api/auth/login", json=corpo)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
