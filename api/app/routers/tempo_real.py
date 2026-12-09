"""WebSocket da equipe: `WS /api/ws?ticket=<ticket>`.

O ticket vem de `POST /api/ws/ticket` (autenticado): vale uma única conexão e
expira em 30 s, para o token de acesso nunca aparecer em URL nem em log.

Canal por loja, filtrado por perfil (a cozinha só recebe pedidos em
produção). As mensagens são avisos curtos; a tela recarrega o estado pela API
ao receber um aviso e sempre que reconecta.

Códigos de fechamento: 4401 token inválido ou vencido (renove e reconecte),
4403 usuário sem loja.
"""

import asyncio
import contextlib
import logging
import secrets
import time
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, Query, WebSocket, WebSocketDisconnect

from app.db import SessionLocal
from app.erros import ErroApi
from app.redis import get_redis
from app.services.eventos import assinatura, proxima, visivel_para_equipe
from app.tenancy import Principal, principal_atual, principal_do_token

router = APIRouter(tags=["tempo real"])
log = logging.getLogger(__name__)

PING_S = 25
TICKET_S = 30
_TICKET = "rgcomanda:ws:ticket:"


@router.post("/ws/ticket")
async def criar_ticket(
    _: Principal = Depends(principal_atual),
    authorization: str = Header(default=""),
) -> dict[str, str]:
    """Troca o token de acesso por um ticket de uso único para o WebSocket."""
    ticket = secrets.token_urlsafe(24)
    token = authorization.removeprefix("Bearer ").strip()
    await get_redis().set(_TICKET + ticket, token, ex=TICKET_S)
    return {"ticket": ticket}


async def _autenticar(ticket: str) -> Principal | None:
    if not ticket:
        return None
    token = await get_redis().getdel(_TICKET + ticket)
    if not token:
        return None
    if isinstance(token, bytes):
        token = token.decode()
    async with SessionLocal() as db:
        try:
            return await principal_do_token(db, token)
        except ErroApi:
            return None


@router.websocket("/ws")
async def ws_equipe(websocket: WebSocket, ticket: str = Query(default="")) -> None:
    principal = await _autenticar(ticket)
    await websocket.accept()
    if principal is None:
        await websocket.close(code=4401, reason="token")
        return
    if principal.loja_id is None:
        await websocket.close(code=4403, reason="sem_loja")
        return

    async def ler() -> None:
        # Só para perceber a desconexão (o cliente não manda nada útil).
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                await websocket.receive_text()

    async def escrever() -> None:
        async with assinatura(principal.loja_id) as ps:
            await websocket.send_json({"tipo": "conectado", "perfil": principal.perfil})
            ultimo_ping = time.monotonic()
            while True:
                if principal.expira_em and datetime.now(UTC) >= principal.expira_em:
                    await websocket.close(code=4401, reason="token_vencido")
                    return
                ev = await proxima(ps, 1.0)
                if ev is not None and visivel_para_equipe(principal.perfil, ev):
                    await websocket.send_json(ev)
                if time.monotonic() - ultimo_ping >= PING_S:
                    ultimo_ping = time.monotonic()
                    await websocket.send_json({"tipo": "ping"})

    tarefas = [asyncio.create_task(ler()), asyncio.create_task(escrever())]
    try:
        await asyncio.wait(tarefas, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tarefas:
            t.cancel()
        for t in tarefas:
            with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                await t
