"""Login, rotação de refresh token e logout.

Opera em sessão "de sistema" (sem RLS): o login precisa achar o usuário
antes de saber a loja. Nunca expõe dados de uma loja a outra: o usuário só é
encontrado pela combinação slug da loja + e-mail.
"""

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import Loja, RefreshToken, SenhaReset, Usuario
from app.schemas.auth import LojaResumo, TokenSaida, UsuarioSessao
from app.security import (
    SENHA_EXEMPLO,
    criar_access_token,
    gerar_refresh_token,
    hash_refresh,
    hash_senha,
    verificar_senha,
)
from app.services import dois_fatores
from app.services.email import enviar_email

_CREDENCIAIS_INVALIDAS = ErroApi("credenciais_invalidas", "E-mail, senha ou loja incorretos.", 401)
_SESSAO_EXPIRADA = ErroApi("sessao_expirada", "Sua sessão expirou. Faça login novamente.", 401)


def _agora() -> datetime:
    return datetime.now(UTC)


async def _emitir(
    db: AsyncSession,
    usuario: Usuario,
    loja: Loja | None,
    familia: uuid.UUID,
    aparelho: str | None = None,
):
    """Cria access token + novo refresh token na família informada."""
    access, expira = criar_access_token(usuario.id, usuario.loja_id, usuario.perfil)
    refresh, refresh_hash = gerar_refresh_token()
    db.add(
        RefreshToken(
            usuario_id=usuario.id,
            familia=familia,
            token_hash=refresh_hash,
            expira_em=_agora() + timedelta(days=get_settings().jwt_refresh_dias),
            aparelho=aparelho,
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


@dataclass
class Desafio2fa:
    """Senha certa, falta o código do app (login em duas etapas)."""

    token: str
    expira_em: datetime


async def login(
    db: AsyncSession,
    loja_slug: str | None,
    email: str,
    senha: str,
    aparelho: str | None = None,
) -> tuple[TokenSaida, str] | Desafio2fa:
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
    if senha == SENHA_EXEMPLO and not get_settings().is_dev:
        raise ErroApi(
            "senha_padrao",
            "Esta é a senha de exemplo, que é pública. Use “Esqueci minha senha”"
            " ou peça ao administrador para gerar uma nova.",
            403,
        )

    if usuario.totp_ativo:
        token = await dois_fatores.criar_desafio(usuario)
        return Desafio2fa(token, _agora() + timedelta(seconds=dois_fatores.DESAFIO_S))

    usuario.ultimo_login = _agora()
    saida, refresh = await _emitir(db, usuario, loja, familia=uuid.uuid4(), aparelho=aparelho)
    await db.commit()
    return saida, refresh


async def concluir_2fa(
    db: AsyncSession, desafio: str, codigo: str, aparelho: str | None = None
) -> tuple[TokenSaida, str]:
    """Segunda etapa do login: o código do app (ou um de recuperação)."""
    dados = await dois_fatores.ler_desafio(desafio)
    linha = (
        await db.execute(
            select(Usuario, Loja)
            .outerjoin(Loja, Loja.id == Usuario.loja_id)
            .where(Usuario.id == uuid.UUID(dados["usuario_id"]))
            .with_for_update(of=Usuario)
        )
    ).first()
    if linha is None or not linha[0].ativo:
        await dois_fatores.encerrar_desafio(desafio)
        raise _CREDENCIAIS_INVALIDAS
    usuario, loja = linha
    if loja is not None and not loja.ativo:
        raise ErroApi("loja_suspensa", "Esta loja está suspensa.", 403)
    try:
        await dois_fatores.conferir(usuario, codigo)
    except ErroApi as e:
        if e.codigo == "codigo_invalido":
            await dois_fatores.errou_desafio(desafio, dados)
        raise
    await dois_fatores.encerrar_desafio(desafio)
    usuario.ultimo_login = _agora()
    saida, refresh = await _emitir(db, usuario, loja, familia=uuid.uuid4(), aparelho=aparelho)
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
    saida, novo = await _emitir(db, usuario, loja, familia=atual.familia, aparelho=atual.aparelho)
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


# --- Senha ----------------------------------------------------------------------------

RESET_MINUTOS = 30


def _recusar_exemplo(senha: str) -> None:
    if senha == SENHA_EXEMPLO:
        raise ErroApi("senha_fraca", "Esta senha é pública. Escolha outra.", 400)


async def _buscar_usuario(
    db: AsyncSession, loja_slug: str | None, email: str
) -> tuple[Usuario | None, Loja | None]:
    email = email.strip().lower()
    if loja_slug:
        loja = await db.scalar(select(Loja).where(Loja.slug == loja_slug.strip().lower()))
        if loja is None:
            return None, None
        usuario = await db.scalar(
            select(Usuario).where(Usuario.loja_id == loja.id, Usuario.email == email)
        )
        return usuario, loja
    usuario = await db.scalar(
        select(Usuario).where(Usuario.loja_id.is_(None), Usuario.email == email)
    )
    return usuario, None


async def trocar_senha(
    db: AsyncSession,
    usuario_id: uuid.UUID,
    atual: str,
    nova: str,
    aparelho: str | None = None,
) -> tuple[TokenSaida, str]:
    """O próprio usuário troca a senha. Derruba as outras sessões abertas e
    devolve uma sessão nova para este aparelho continuar logado."""
    linha = (
        await db.execute(
            select(Usuario, Loja)
            .outerjoin(Loja, Loja.id == Usuario.loja_id)
            .where(Usuario.id == usuario_id)
        )
    ).first()
    if linha is None:
        raise _SESSAO_EXPIRADA
    usuario, loja = linha
    if not verificar_senha(atual, usuario.senha_hash):
        raise ErroApi("senha_atual_incorreta", "A senha atual não confere.", 400)
    if atual == nova:
        raise ErroApi("senha_igual", "A nova senha precisa ser diferente da atual.", 400)
    _recusar_exemplo(nova)
    usuario.senha_hash = hash_senha(nova)
    await revogar_sessoes_do_usuario(db, usuario.id)
    saida, refresh = await _emitir(db, usuario, loja, familia=uuid.uuid4(), aparelho=aparelho)
    await db.commit()
    return saida, refresh


async def pedir_reset(db: AsyncSession, loja_slug: str | None, email: str) -> None:
    """Envia o link de redefinição, se a conta existir. A resposta para quem
    pediu é sempre a mesma, para não revelar quais e-mails existem."""
    usuario, loja = await _buscar_usuario(db, loja_slug, email)
    if usuario is None or not usuario.ativo or (loja is not None and not loja.ativo):
        return
    agora = _agora()
    # Um pedido novo invalida os anteriores ainda não usados.
    await db.execute(
        update(SenhaReset)
        .where(SenhaReset.usuario_id == usuario.id, SenhaReset.usado_em.is_(None))
        .values(usado_em=agora)
    )
    token = secrets.token_urlsafe(32)
    db.add(
        SenhaReset(
            usuario_id=usuario.id,
            token_hash=hash_refresh(token),
            expira_em=agora + timedelta(minutes=RESET_MINUTOS),
        )
    )
    await db.commit()
    s = get_settings()
    link = f"{s.public_base_url.rstrip('/')}/redefinir-senha?token={token}"
    onde = f" na loja {loja.nome}" if loja else ""
    await enviar_email(
        usuario.email,
        f"{s.product_name}: redefinir sua senha",
        f"Olá, {usuario.nome}.\n\n"
        f"Recebemos um pedido para redefinir a sua senha{onde}. Para criar uma nova,"
        f" abra o link abaixo em até {RESET_MINUTOS} minutos:\n\n{link}\n\n"
        "Se não foi você, ignore este e-mail: a senha atual continua valendo.\n\n"
        f"{s.rodape}\n",
    )


async def redefinir_senha(db: AsyncSession, token: str, nova: str) -> None:
    pedido = await db.scalar(
        select(SenhaReset).where(SenhaReset.token_hash == hash_refresh(token)).with_for_update()
    )
    if pedido is None or pedido.usado_em is not None or pedido.expira_em <= _agora():
        raise ErroApi(
            "link_invalido",
            "Este link de redefinição não vale mais. Peça um novo.",
            400,
        )
    _recusar_exemplo(nova)
    usuario = await db.get(Usuario, pedido.usuario_id)
    if usuario is None or not usuario.ativo:
        raise ErroApi("link_invalido", "Este link de redefinição não vale mais. Peça um novo.", 400)
    pedido.usado_em = _agora()
    usuario.senha_hash = hash_senha(nova)
    await revogar_sessoes_do_usuario(db, usuario.id)
    await db.commit()
