"""Rate limit simples em janela fixa, guardado no Redis."""

from app.erros import ErroApi
from app.redis import get_redis


async def limitar(chave: str, limite: int, janela_s: int = 60) -> None:
    """Conta uma tentativa em `chave`; acima do limite, responde 429."""
    r = get_redis()
    k = f"rgcomanda:rl:{chave}"
    async with r.pipeline(transaction=True) as p:
        p.incr(k)
        p.expire(k, janela_s, nx=True)
        total, _ = await p.execute()
    if total > limite:
        ttl = await r.ttl(k)
        raise ErroApi(
            "muitas_requisicoes",
            "Muitas tentativas. Aguarde um instante e tente novamente.",
            429,
            {"tentar_em_s": max(ttl, 1)},
        )
