"""Endurecimento HTTP: cabeçalhos de segurança e limite geral por IP.

Middleware ASGI puro (não atrapalha SSE nem WebSocket). O IP do cliente vem de
`scope["client"]`, que o Uvicorn preenche a partir do X-Forwarded-For enviado
pelo Nginx (`--proxy-headers --forwarded-allow-ips`).
"""

import json
import logging

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.erros import corpo_erro
from app.redis import get_redis

log = logging.getLogger(__name__)

# A API só devolve JSON, CSV, PDF e imagens: nada dela precisa rodar script.
CABECALHOS = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
]
HSTS = (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
ISENTOS = ("/api/health", "/api/docs", "/api/openapi.json")


class SegurancaMiddleware:
    def __init__(self, app: ASGIApp, *, limite_por_min: int, hsts: bool) -> None:
        self.app = app
        self.limite = limite_por_min
        self.extras = CABECALHOS + ([HSTS] if hsts else [])

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        caminho: str = scope.get("path", "")
        if self.limite and caminho.startswith("/api/") and not caminho.startswith(ISENTOS):
            ip = (scope.get("client") or ("desconhecido", 0))[0]
            if await self._excedeu(ip):
                await self._responder_429(send)
                return

        docs = caminho.startswith("/api/docs")

        async def enviar(msg: Message) -> None:
            if msg["type"] == "http.response.start":
                existentes = {k.lower() for k, _ in msg.get("headers", [])}
                extras = [
                    (k, v)
                    for k, v in self.extras
                    # a página do Swagger precisa de script; só ela fica sem CSP
                    if k not in existentes and not (docs and k == b"content-security-policy")
                ]
                msg["headers"] = list(msg.get("headers", [])) + extras
            await send(msg)

        await self.app(scope, receive, enviar)

    async def _excedeu(self, ip: str) -> bool:
        try:
            r = get_redis()
            k = f"rgcomanda:rl:ip:{ip}"
            async with r.pipeline(transaction=True) as p:
                p.incr(k)
                p.expire(k, 60, nx=True)
                total, _ = await p.execute()
        except Exception:  # Redis fora do ar não derruba a API
            log.warning("rate limit indisponível", exc_info=True)
            return False
        return int(total) > self.limite

    async def _responder_429(self, send: Send) -> None:
        corpo = json.dumps(
            corpo_erro(
                "muitas_requisicoes",
                "Muitas requisições. Aguarde um instante e tente novamente.",
                {"tentar_em_s": 60},
            )
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"retry-after", b"60"),
                    *self.extras,
                ],
            }
        )
        await send({"type": "http.response.body", "body": corpo})
