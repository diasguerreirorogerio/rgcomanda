"""Avaliação depois da conta: nota de 1 a 5 e um comentário opcional.

O cliente avalia uma conta fechada há pouco (até `JANELA`), uma vez por conta.
Na mesa o aparelho já conhece o id da conta (veio em todas as respostas);
no balcão, totem e online o id vem junto do token do aparelho.
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Avaliacao, Loja, PontoAtendimento, Sessao

JANELA = timedelta(hours=12)
# Só links do Google (perfil da empresa / Maps): o botão não leva o cliente a
# outro site, mesmo que alguém grave outra coisa na config.
HOSTS_GOOGLE = ("g.page", "maps.app.goo.gl", "goo.gl", "google.com", "google.com.br")


def link_google_valido(url: str) -> bool:
    try:
        partes = urlsplit(url)
    except ValueError:
        return False
    host = (partes.hostname or "").lower()
    if partes.scheme != "https" or partes.username or partes.password or partes.port:
        return False
    return any(host == h or host.endswith("." + h) for h in HOSTS_GOOGLE)


def convite_google(loja: Loja, nota: int) -> str | None:
    """Link para avaliar a loja no Google quando a nota é boa (config da loja)."""
    cfg = loja.config or {}
    url = (cfg.get("google_avaliacao_url") or "").strip()
    minima = int(cfg.get("google_avaliacao_nota_minima") or 5)
    if not url or nota < minima or not link_google_valido(url):
        return None
    return url


async def avaliar(
    db: AsyncSession,
    *,
    ponto: PontoAtendimento,
    sessao_id: uuid.UUID,
    nota: int,
    comentario: str | None,
    x_sessao: str | None,
) -> Avaliacao:
    sessao = await db.scalar(
        select(Sessao).where(
            Sessao.loja_id == ponto.loja_id, Sessao.ponto_id == ponto.id, Sessao.id == sessao_id
        )
    )
    if sessao is None or (ponto.tipo != "mesa" and sessao.token_acesso != x_sessao):
        raise ErroApi("sessao_nao_encontrada", "Conta não encontrada.", 404)
    agora = datetime.now(UTC)
    if sessao.status != "fechada" or sessao.fechada_em is None:
        raise ErroApi("conta_aberta", "Dá para avaliar depois que a conta fecha.", 409)
    if agora - sessao.fechada_em > JANELA:
        raise ErroApi("avaliacao_expirada", "O prazo para avaliar esta conta acabou.", 409)
    resultado = await db.execute(
        insert(Avaliacao)
        .values(
            id=uuid.uuid4(),
            loja_id=ponto.loja_id,
            sessao_id=sessao.id,
            nota=nota,
            comentario=(comentario or "").strip() or None,
        )
        .on_conflict_do_nothing(index_elements=["loja_id", "sessao_id"])
        .returning(Avaliacao.id)
    )
    if resultado.scalar() is None:
        raise ErroApi("ja_avaliada", "Esta conta já foi avaliada. Obrigado!", 409)
    await db.commit()
    return await db.scalar(
        select(Avaliacao).where(
            Avaliacao.loja_id == ponto.loja_id, Avaliacao.sessao_id == sessao.id
        )
    )


def saida(a: Avaliacao, ponto: str | None = None) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "sessao_id": str(a.sessao_id),
        "nota": a.nota,
        "comentario": a.comentario,
        "ponto": ponto,
        "criado_em": a.criado_em.isoformat(),
    }


async def resumo(
    db: AsyncSession, loja_id: uuid.UUID, de: datetime, ate: datetime
) -> dict[str, Any]:
    linhas = (
        await db.execute(
            select(Avaliacao.nota, func.count())
            .where(
                Avaliacao.loja_id == loja_id, Avaliacao.criado_em >= de, Avaliacao.criado_em < ate
            )
            .group_by(Avaliacao.nota)
        )
    ).all()
    por_nota = {n: 0 for n in range(1, 6)}
    for nota, qtd in linhas:
        por_nota[nota] = qtd
    total = sum(por_nota.values())
    media = round(sum(n * q for n, q in por_nota.items()) / total, 2) if total else None
    return {"total": total, "media": media, "por_nota": {str(k): v for k, v in por_nota.items()}}


async def listar(
    db: AsyncSession, loja_id: uuid.UUID, de: datetime, ate: datetime, nota: int | None, limite: int
) -> list[dict[str, Any]]:
    stmt = (
        select(Avaliacao, PontoAtendimento.identificador)
        .join(Sessao, (Sessao.id == Avaliacao.sessao_id) & (Sessao.loja_id == Avaliacao.loja_id))
        .join(
            PontoAtendimento,
            (PontoAtendimento.id == Sessao.ponto_id) & (PontoAtendimento.loja_id == Sessao.loja_id),
        )
        .where(Avaliacao.loja_id == loja_id, Avaliacao.criado_em >= de, Avaliacao.criado_em < ate)
        .order_by(Avaliacao.criado_em.desc())
        .limit(limite)
    )
    if nota is not None:
        stmt = stmt.where(Avaliacao.nota == nota)
    return [saida(a, ident) for a, ident in (await db.execute(stmt)).all()]
