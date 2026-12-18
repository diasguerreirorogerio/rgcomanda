"""Painel de senhas na TV: números dos pedidos de balcão, totem e online.

Configuração em `loja.config["senhas"]`: ativo, token (o link da TV),
tipos de ponto mostrados, se mostra o primeiro nome do cliente e por
quantos minutos um pedido pronto fica na tela."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Loja, Pedido, PontoAtendimento, Sessao

TIPOS = ("balcao", "totem", "online", "ifood", "mesa")
PADRAO: dict[str, Any] = {
    "ativo": False,
    "token": None,
    "tipos": ["balcao", "totem", "online"],
    "mostrar_nome": False,
    "pronto_min": 20,
    "falar": True,
}


def config_senhas(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("senhas") or {})}


def novo_token() -> str:
    return secrets.token_urlsafe(18)


def link(token: str | None) -> str | None:
    if not token:
        return None
    return f"{get_settings().public_base_url.rstrip('/')}/senhas/{token}"


def _nome(nome: str | None) -> str | None:
    if not nome:
        return None
    return nome.split()[0][:20]


async def painel(db: AsyncSession, loja: Loja) -> dict[str, Any]:
    cfg = config_senhas(loja)
    agora = datetime.now(UTC)
    hoje = agora.astimezone(ZoneInfo(loja.fuso)).date()
    linhas = (
        await db.execute(
            select(Pedido, Sessao.nome_cliente)
            .join(Sessao, and_(Sessao.loja_id == Pedido.loja_id, Sessao.id == Pedido.sessao_id))
            .join(
                PontoAtendimento,
                and_(
                    PontoAtendimento.loja_id == Sessao.loja_id,
                    PontoAtendimento.id == Sessao.ponto_id,
                ),
            )
            .where(
                Pedido.loja_id == loja.id,
                Pedido.data_ref == hoje,
                Pedido.status.in_(("recebido", "em_preparo", "pronto")),
                PontoAtendimento.tipo.in_(cfg["tipos"]),
            )
            .order_by(Pedido.numero)
        )
    ).all()
    corte = agora - timedelta(minutes=int(cfg["pronto_min"]))
    preparando, prontos = [], []
    for pedido, nome in linhas:
        item = {
            "numero": pedido.numero,
            "nome": _nome(nome) if cfg["mostrar_nome"] else None,
        }
        if pedido.status == "pronto":
            if pedido.pronto_em and pedido.pronto_em < corte:
                continue
            item["pronto_em"] = pedido.pronto_em.isoformat() if pedido.pronto_em else None
            prontos.append(item)
        else:
            preparando.append(item)
    prontos.sort(key=lambda i: i.get("pronto_em") or "", reverse=True)
    return {
        "loja": {"nome": loja.nome, "logo_url": loja.logo_url, "cor_primaria": loja.cor_primaria},
        "falar": bool(cfg["falar"]),
        "preparando": preparando,
        "prontos": prontos,
        "agora": agora.isoformat(),
    }
