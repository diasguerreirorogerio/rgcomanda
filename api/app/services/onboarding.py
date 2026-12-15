"""Criação de loja completa: loja, usuário dono, mesas/balcão e cardápio de
exemplo. Usada pela plataforma (superadmin) e pelo cadastro público."""

from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, PontoAtendimento, Usuario
from app.models.loja import CONFIG_PADRAO
from app.security import hash_senha
from app.services.cardapio import invalidar_cache
from app.services.cardapio_exemplo import criar_cardapio_exemplo
from app.services.qrcodes import gerar_qr_token


async def criar_loja(
    db: AsyncSession,
    *,
    dados_loja: dict[str, Any],
    slug: str,
    dono_nome: str,
    dono_email: str,
    dono_senha: str,
    mesas: int = 10,
    balcao: bool = True,
    cardapio_exemplo: bool = True,
) -> tuple[Loja, Usuario]:
    loja = Loja(**dados_loja, slug=slug, config=dict(CONFIG_PADRAO))
    db.add(loja)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ErroApi("slug_em_uso", "Já existe uma loja com este endereço.", 409) from None
    dono = Usuario(
        loja_id=loja.id,
        nome=dono_nome.strip(),
        email=dono_email,
        senha_hash=hash_senha(dono_senha),
        perfil="dono",
    )
    db.add(dono)
    pontos = [("mesa", f"Mesa {n:02d}") for n in range(1, mesas + 1)]
    if balcao:
        pontos.append(("balcao", "Balcão"))
    db.add_all(
        PontoAtendimento(loja_id=loja.id, tipo=t, identificador=i, qr_token=gerar_qr_token())
        for t, i in pontos
    )
    if cardapio_exemplo:
        await criar_cardapio_exemplo(db, loja.id)
    await db.commit()
    await invalidar_cache(loja.id)
    await db.refresh(loja)
    await db.refresh(dono)
    return loja, dono
