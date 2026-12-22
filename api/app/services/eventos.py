"""Eventos: log de auditoria (tabela `evento`) e tempo real (Redis pub/sub).

Fluxo: o serviço grava o evento na mesma transação da mudança
(`registrar`) e, depois do commit, avisa as telas (`publicar`). As
mensagens de tempo real são pequenas: quem recebe recarrega o estado pela
API, então perder uma mensagem nunca deixa a tela errada por muito tempo
(e a reconexão sempre recarrega tudo).

Formato publicado no canal da loja:
    {"tipo": "pedido.criado", "pedido_id": "...", "sessao_id": "...",
     "ponto_id": "...", "status": "recebido", "numero": 12, "ts": "..."}
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from redis.asyncio.client import PubSub
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Evento
from app.redis import get_redis

log = logging.getLogger(__name__)

# Eventos que a cozinha recebe (o resto é para salão e caixa).
TIPOS_COZINHA = (
    "pedido.criado",
    "pedido.atualizado",
    "loja.pausa",
    "cardapio.disponibilidade",
)
# O que o cliente recebe pelo SSE (nada de ids internos de outras mesas).
CAMPOS_PUBLICOS = ("tipo", "pedido_id", "numero", "status", "chamado", "pagamento_id")
AGUARDANDO = ("aguardando_confirmacao", "aguardando_pagamento")


def canal(loja_id: uuid.UUID | str) -> str:
    return f"rgcomanda:loja:{loja_id}"


def registrar(
    db: AsyncSession,
    loja_id: uuid.UUID,
    tipo: str,
    *,
    ref_tabela: str | None = None,
    ref_id: uuid.UUID | None = None,
    usuario_id: uuid.UUID | None = None,
    dados: dict[str, Any] | None = None,
) -> Evento:
    """Acrescenta o evento de auditoria à transação corrente (append-only)."""
    ev = Evento(
        loja_id=loja_id,
        tipo=tipo,
        ref_tabela=ref_tabela,
        ref_id=ref_id,
        usuario_id=usuario_id,
        dados=dados or {},
    )
    db.add(ev)
    return ev


async def publicar(loja_id: uuid.UUID, tipo: str, **dados: Any) -> None:
    """Avisa as telas da loja. Falha do Redis não desfaz nada: só é registrada
    (as telas se corrigem ao recarregar)."""
    msg = {"tipo": tipo, **{k: _texto(v) for k, v in dados.items()}}
    msg["ts"] = datetime.now(UTC).isoformat()
    try:
        await get_redis().publish(canal(loja_id), json.dumps(msg))
    except Exception:
        log.exception("publicar_evento_falhou", extra={"tipo": tipo})


def _texto(v: Any) -> Any:
    return str(v) if isinstance(v, uuid.UUID) else v


@asynccontextmanager
async def assinatura(loja_id: uuid.UUID) -> AsyncIterator[PubSub]:
    ps = get_redis().pubsub(ignore_subscribe_messages=True)
    await ps.subscribe(canal(loja_id))
    try:
        yield ps
    finally:
        try:
            await ps.unsubscribe()
            await ps.aclose()
        except Exception:
            log.debug("assinatura_fechada_com_erro", exc_info=True)


async def proxima(ps: PubSub, espera_s: float) -> dict[str, Any] | None:
    """Próxima mensagem do canal, ou None se nada chegou em `espera_s`."""
    msg = await ps.get_message(ignore_subscribe_messages=True, timeout=espera_s)
    if not msg or msg.get("type") != "message":
        return None
    try:
        return json.loads(msg["data"])
    except (TypeError, ValueError):
        return None


# --- Filtros -------------------------------------------------------------------------


def visivel_para_equipe(perfil: str, ev: dict[str, Any]) -> bool:
    """Cozinha vê só pedidos que já foram para a produção; os demais perfis
    da loja veem tudo (pedidos, chamados, sessões)."""
    if perfil != "cozinha":
        return True
    return ev.get("tipo") in TIPOS_COZINHA and ev.get("status") not in AGUARDANDO


def para_cliente(
    ev: dict[str, Any], ponto_id: uuid.UUID, tipo_ponto: str, sessao_id: uuid.UUID | None
) -> dict[str, Any] | None:
    """Mesa: eventos do ponto. Balcão/totem: só da sessão deste aparelho.
    Devolve a mensagem reduzida (sem ids de outras sessões), ou None."""
    if ev.get("ponto_id") != str(ponto_id):
        return None
    if tipo_ponto != "mesa" and (sessao_id is None or ev.get("sessao_id") != str(sessao_id)):
        return None
    return {k: ev[k] for k in CAMPOS_PUBLICOS if k in ev}
