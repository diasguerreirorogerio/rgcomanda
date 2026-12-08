"""Login, rotação de refresh token e logout.

Opera em sessão "de sistema" (sem RLS): o login precisa achar o usuário
antes de saber a loja. Nunca expõe dados de uma loja a outra: o usuário só é
encontrado pela combinação slug da loja + e-mail.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import Loja, RefreshToken, Usuario
from app.schemas.auth import LojaResumo, TokenSaida, UsuarioSessao
from app.security import (
    criar_access_token,
    gerar_refresh_token,
    hash_refresh,
    verificar_senha,
)

_CREDENCIAIS_INVALIDAS = ErroApi("credenciais_invalidas", "E-mail, senha ou loja incorretos.", 401)
_SESSAO_EXPIRADA = ErroApi("sessao_expirada", "Sua sessão expirou. Faça login novamente.", 401)


def _agora() -> datetime:
    return datetime.now(UTC)


async def _emitir(db: AsyncSession, usuario: Usuario, loja: Loja | None, familia: uuid.UUID):
    """Cria access token + novo refresh token na família informada."""
    access, expira = criar_access_token(usuario.id, usuario.loja_id, usuario.perfil)
    refresh, refresh_hash = gerar_refresh_token()
    db.add(
        RefreshToken(
            usuario_id=usuario.id,
            familia=familia,
            token_hash=refresh_hash,
            expira_em=_agora() + timedelta(days=get_settings().jwt_refresh_dias),
        )
    )
    saida = TokenSaida(
        access_token=access,
        expira_em=expira,
        usuario=UsuarioSessao(
            id=usuario.id,
            nome=usuario.nome,
            email=usuario.email,
            perfil=usuario.perfil,
            loja=LojaResumo.model_validate(loja, from_attributes=True) if loja else None,
        ),
    )
    return saida, refresh


async def login(
    db: AsyncSession, loja_slug: str | None, email: str, senha: str
) -> tuple[TokenSaida, str]:
    email = email.strip().lower()
    loja: Loja | None = None
    if loja_slug:
        loja = await db.scalar(select(Loja).where(Loja.slug == loja_slug.strip().lower()))
        usuario = (
            await db.scalar(
                select(Usuario).where(Usuario.loja_id == loja.id, Usuario.email == email)
            )
            if loja
            else None
        )
    else:
        usuario = await db.scalar(
            select(Usuario).where(Usuario.loja_id.is_(None), Usuario.email == email)
        )

    # Sempre verifica a senha (mesmo sem usuário) para tempo de resposta constante.
    senha_ok = verificar_senha(senha, usuario.senha_hash if usuario else None)
    if usuario is None or not senha_ok or not usuario.ativo:
        raise _CREDENCIAIS_INVALIDAS
    if loja is not None and not loja.ativo:
        raise ErroApi("loja_suspensa", "Esta loja está suspensa.", 403)

    usuario.ultimo_login = _agora()
    saida, refresh = await _emitir(db, usuario, loja, familia=uuid.uuid4())
    await db.commit()
    return saida, refresh


async def renovar(db: AsyncSession, refresh: str | None) -> tuple[TokenSaida, str]:
    if not refresh:
        raise _SESSAO_EXPIRADA
    atual = await db.scalar(
        select(RefreshToken)
        .where(RefreshToken.token_hash == hash_refresh(refresh))
        .with_for_update()
    )
    if atual is None:
        raise _SESSAO_EXPIRADA

    if atual.usado_em is not None or atual.revogado_em is not None:
        # Reuso de token já trocado: possível roubo. Derruba a família inteira.
        await _revogar_familia(db, atual.familia)
        await db.commit()
        raise _SESSAO_EXPIRADA
    if atual.expira_em <= _agora():
        raise _SESSAO_EXPIRADA

    linha = (
        await db.execute(
            select(Usuario, Loja)
            .outerjoin(Loja, Loja.id == Usuario.loja_id)
            .where(Usuario.id == atual.usuario_id)
        )
    ).first()
    if linha is None:
        raise _SESSAO_EXPIRADA
    usuario, loja = linha
    if not usuario.ativo or (loja is not None and not loja.ativo):
        await _revogar_familia(db, atual.familia)
        await db.commit()
        raise _SESSAO_EXPIRADA

    atual.usado_em = _agora()
    saida, novo = await _emitir(db, usuario, loja, familia=atual.familia)
    await db.commit()
    return saida, novo


async def logout(db: AsyncSession, refresh: str | None) -> None:
    if not refresh:
        return
    familia = await db.scalar(
        select(RefreshToken.familia).where(RefreshToken.token_hash == hash_refresh(refresh))
    )
    if familia is not None:
        await _revogar_familia(db, familia)
        await db.commit()


async def _revogar_familia(db: AsyncSession, familia: uuid.UUID) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.familia == familia, RefreshToken.revogado_em.is_(None))
        .values(revogado_em=_agora())
    )


async def revogar_sessoes_do_usuario(db: AsyncSession, usuario_id: uuid.UUID) -> None:
    """Derruba todos os refresh tokens do usuário (ex.: desativado, senha trocada)."""
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.usuario_id == usuario_id, RefreshToken.revogado_em.is_(None))
        .values(revogado_em=_agora())
    )
