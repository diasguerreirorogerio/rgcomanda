"""Aparelhos conectados: cada login é uma família de refresh tokens.

Mostra só navegador e sistema (nada de IP) e deixa o próprio usuário encerrar
um acesso esquecido em outro celular ou computador.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import RefreshToken
from app.security import hash_refresh

# A ordem importa: Edge e Opera também se dizem Chrome, e Chrome se diz Safari.
_NAVEGADORES = (
    ("Edg", "Edge"),
    ("OPR/", "Opera"),
    ("SamsungBrowser", "Samsung Internet"),
    ("Firefox", "Firefox"),
    ("FxiOS", "Firefox"),
    ("CriOS", "Chrome"),
    ("Chrome", "Chrome"),
    ("Safari", "Safari"),
)
_SISTEMAS = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("Windows", "Windows"),
    ("CrOS", "Chromebook"),
    ("Macintosh", "Mac"),
    ("Linux", "Linux"),
)


def descrever(user_agent: str | None) -> str | None:
    """ "Chrome · Android" a partir do User-Agent; None se não reconhecer nada."""
    ua = user_agent or ""
    partes = [next((n for k, n in tabela if k in ua), None) for tabela in (_NAVEGADORES, _SISTEMAS)]
    return " · ".join(p for p in partes if p) or None


async def _familia_atual(
    db: AsyncSession, usuario_id: uuid.UUID, refresh: str | None
) -> uuid.UUID | None:
    if not refresh:
        return None
    return await db.scalar(
        select(RefreshToken.familia).where(
            RefreshToken.token_hash == hash_refresh(refresh),
            RefreshToken.usuario_id == usuario_id,
        )
    )


async def listar(
    db: AsyncSession, usuario_id: uuid.UUID, refresh: str | None
) -> list[dict[str, Any]]:
    atual = await _familia_atual(db, usuario_id, refresh)
    inicio = (
        select(RefreshToken.familia, func.min(RefreshToken.criado_em).label("entrou_em"))
        .where(RefreshToken.usuario_id == usuario_id)
        .group_by(RefreshToken.familia)
        .subquery()
    )
    linhas = (
        await db.execute(
            select(RefreshToken, inicio.c.entrou_em)
            .join(inicio, inicio.c.familia == RefreshToken.familia)
            .where(
                RefreshToken.usuario_id == usuario_id,
                RefreshToken.usado_em.is_(None),
                RefreshToken.revogado_em.is_(None),
                RefreshToken.expira_em > datetime.now(UTC),
            )
            .order_by(RefreshToken.criado_em.desc())
        )
    ).all()
    saida = [
        {
            "id": str(t.familia),
            "aparelho": t.aparelho,
            "entrou_em": entrou.isoformat(),
            "ultimo_uso_em": t.criado_em.isoformat(),
            "atual": t.familia == atual,
        }
        for t, entrou in linhas
    ]
    return sorted(saida, key=lambda a: not a["atual"])


async def encerrar(db: AsyncSession, usuario_id: uuid.UUID, familia: uuid.UUID) -> None:
    r = await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.usuario_id == usuario_id,
            RefreshToken.familia == familia,
            RefreshToken.revogado_em.is_(None),
        )
        .values(revogado_em=datetime.now(UTC))
    )
    if not r.rowcount:
        raise ErroApi("nao_encontrado", "Este acesso já foi encerrado.", 404)
    await db.commit()


async def encerrar_outros(db: AsyncSession, usuario_id: uuid.UUID, refresh: str | None) -> int:
    """Encerra todos menos o aparelho que pediu."""
    atual = await _familia_atual(db, usuario_id, refresh)
    if atual is None:
        raise ErroApi("sessao_expirada", "Entre de novo para usar esta opção.", 401)
    outros = [a for a in await listar(db, usuario_id, refresh) if not a["atual"]]
    await db.execute(
        update(RefreshToken)
        .where(
            RefreshToken.usuario_id == usuario_id,
            RefreshToken.familia != atual,
            RefreshToken.revogado_em.is_(None),
        )
        .values(revogado_em=datetime.now(UTC))
    )
    await db.commit()
    return len(outros)
