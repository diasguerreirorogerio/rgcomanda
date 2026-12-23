"""Helpers para criar dados de teste."""

import uuid
from datetime import date, datetime
from zoneinfo import ZoneInfo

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


async def criar_categoria(db: AsyncSession, loja: Loja, nome: str = "Lanches", **extra):  # type: ignore[no-untyped-def]
    from app.models import Categoria

    c = Categoria(loja_id=loja.id, nome=nome, **extra)
    db.add(c)
    await db.commit()
    return c


async def criar_produto(db: AsyncSession, loja: Loja, categoria, nome: str = "X-Burger", **extra):  # type: ignore[no-untyped-def]
    from decimal import Decimal

    from app.models import Produto

    extra.setdefault("preco", Decimal("20.00"))
    p = Produto(loja_id=loja.id, categoria_id=categoria.id, nome=nome, **extra)
    db.add(p)
    await db.commit()
    return p


async def dono_logado(client: AsyncClient, db: AsyncSession, perfil: str = "dono"):  # type: ignore[no-untyped-def]
    """Cria loja + usuário e devolve (loja, headers)."""
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja, perfil)
    return loja, await logar(client, loja, u)


async def criar_ponto(db: AsyncSession, loja: Loja, identificador: str = "Mesa 01", **extra):  # type: ignore[no-untyped-def]
    from app.models import PontoAtendimento
    from app.services.qrcodes import gerar_qr_token

    p = PontoAtendimento(
        loja_id=loja.id, identificador=identificador, qr_token=gerar_qr_token(), **extra
    )
    db.add(p)
    await db.commit()
    return p


def chave() -> dict[str, str]:
    return {"Idempotency-Key": uuid.uuid4().hex}


def hoje_na_loja() -> date:
    """O dia no fuso das lojas de teste. `date.today()` é o dia do servidor (UTC),
    que já virou entre 21h e meia-noite em São Paulo."""
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()
