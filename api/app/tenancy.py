"""Isolamento por loja (multi-tenant).

Duas barreiras:

1. Aplicação: rotas de loja recebem uma sessão de banco obtida por
   `db_loja`, que exige um usuário autenticado e usa o `loja_id` do token,
   nunca um parâmetro enviado pelo cliente.
2. Banco: ao iniciar cada transação dessa sessão, executamos
   `SET LOCAL ROLE rgcomanda_rls` e `set_config('app.loja_id', ...)`. O papel
   `rgcomanda_rls` não é dono das tabelas nem superusuário, então as políticas
   de Row Level Security (criadas nas migrations) valem para ele e só
   enxergam linhas da loja corrente. Sem `app.loja_id`, nenhuma linha.

Sessões sem `loja_id` em `session.info` (login, plataforma, seed, worker)
rodam com o papel da conexão e não sofrem RLS: use-as só em código de sistema.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime

from fastapi import Depends, Header
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.db import get_db
from app.erros import ErroApi
from app.logs import loja_id_ctx
from app.models import Loja, Usuario
from app.rls import RLS_ROLE
from app.security import decodificar_access_token

_INFO_LOJA = "loja_id"


@event.listens_for(Session, "after_begin")
def _aplicar_rls(session: Session, _transaction, connection) -> None:  # type: ignore[no-untyped-def]
    loja_id = session.info.get(_INFO_LOJA)
    if loja_id is None:
        return
    connection.exec_driver_sql(f"SET LOCAL ROLE {RLS_ROLE}")
    connection.execute(
        text("SELECT set_config('app.loja_id', :loja, true)"), {"loja": str(loja_id)}
    )


async def ativar_loja(db: AsyncSession, loja_id: uuid.UUID) -> AsyncSession:
    """Restringe a sessão à loja. Encerra a transação corrente (se houver)
    para que a próxima já comece com o papel e a loja aplicados."""
    if db.in_transaction():
        await db.commit()
    db.info[_INFO_LOJA] = loja_id
    loja_id_ctx.set(str(loja_id))
    return db


@dataclass(frozen=True)
class Principal:
    usuario_id: uuid.UUID
    loja_id: uuid.UUID | None
    perfil: str
    nome: str
    email: str
    expira_em: datetime | None = None


def _extrair_bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    tipo, _, token = authorization.partition(" ")
    return token if tipo.lower() == "bearer" and token else None


async def principal_do_token(db: AsyncSession, token: str | None) -> Principal:
    """Valida o JWT e confere no banco se usuário e loja seguem ativos.
    Usado pelas rotas HTTP e pelo WebSocket."""
    claims = decodificar_access_token(token) if token else None
    if claims is None:
        raise ErroApi("nao_autenticado", "Faça login para continuar.", 401)

    linha = (
        await db.execute(
            select(Usuario, Loja.ativo)
            .outerjoin(Loja, Loja.id == Usuario.loja_id)
            .where(Usuario.id == claims.usuario_id)
        )
    ).first()
    # Encerra a transação "de sistema" antes de qualquer ativação de loja.
    await db.commit()

    if linha is None:
        raise ErroApi("nao_autenticado", "Sessão inválida. Faça login novamente.", 401)
    usuario, loja_ativa = linha
    if not usuario.ativo or usuario.loja_id != claims.loja_id:
        raise ErroApi("nao_autenticado", "Sessão inválida. Faça login novamente.", 401)
    if usuario.loja_id is not None and not loja_ativa:
        raise ErroApi("loja_suspensa", "Esta loja está suspensa.", 403)

    if usuario.loja_id is not None:
        loja_id_ctx.set(str(usuario.loja_id))
    return Principal(
        usuario_id=usuario.id,
        loja_id=usuario.loja_id,
        perfil=usuario.perfil,
        nome=usuario.nome,
        email=usuario.email,
        expira_em=claims.expira_em,
    )


async def principal_atual(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> Principal:
    return await principal_do_token(db, _extrair_bearer(authorization))


def exigir_perfil(*perfis: str):  # type: ignore[no-untyped-def]
    """Dependência que exige um dos perfis informados."""

    async def _dep(principal: Principal = Depends(principal_atual)) -> Principal:
        if principal.perfil not in perfis:
            raise ErroApi("proibido", "Seu perfil não tem acesso a esta ação.", 403)
        return principal

    return _dep


async def db_loja(
    principal: Principal = Depends(principal_atual),
    db: AsyncSession = Depends(get_db),
) -> AsyncSession:
    """Sessão de banco restrita à loja do usuário autenticado (com RLS)."""
    if principal.loja_id is None:
        raise ErroApi("proibido", "Esta ação é exclusiva de usuários de uma loja.", 403)
    return await ativar_loja(db, principal.loja_id)
