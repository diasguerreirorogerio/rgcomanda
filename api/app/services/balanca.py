"""Balança por quilo (self-service e padaria).

A balança fica ligada ao computador da loja. O agente local (o mesmo da
impressora, com `--balanca`) lê o peso pela porta serial e manda para a API a
cada leitura. A leitura fica no Redis por poucos segundos: o atendente ou o
caixa toca em "Ler balança" ao lançar um produto vendido por kg e o peso entra
como quantidade. Peso velho (agente desligado, balança parada) não serve.
"""

import json
import uuid
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.erros import ErroApi
from app.redis import get_redis

VALIDADE_S = 8  # leitura mais velha que isto é descartada
PESO_MAX = Decimal("300")  # kg; acima disso é erro de leitura


def _chave(loja_id: uuid.UUID | str) -> str:
    return f"rgcomanda:balanca:{loja_id}"


def normalizar_peso(peso: Decimal) -> Decimal:
    if peso < 0 or peso > PESO_MAX:
        raise ErroApi("peso_invalido", "Leitura de peso fora da faixa da balança.", 422)
    return peso.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


async def gravar(
    loja_id: uuid.UUID,
    *,
    peso_kg: Decimal,
    estavel: bool,
    balanca: str,
    impressora: str,
) -> dict[str, Any]:
    leitura = {
        "peso_kg": str(normalizar_peso(peso_kg)),
        "estavel": estavel,
        "balanca": balanca[:40],
        "agente": impressora[:60],
        "lido_em": datetime.now(UTC).isoformat(),
    }
    await get_redis().set(_chave(loja_id), json.dumps(leitura), ex=VALIDADE_S)
    return leitura


async def ultima(loja_id: uuid.UUID) -> dict[str, Any]:
    """Última leitura estável e recente. Sem leitura: erro explicando o motivo."""
    bruto = await get_redis().get(_chave(loja_id))
    if not bruto:
        raise ErroApi(
            "balanca_sem_leitura",
            "A balança não mandou peso agora. Confira se o agente da balança está ligado.",
            404,
        )
    leitura = json.loads(bruto)
    if not leitura.get("estavel"):
        raise ErroApi(
            "peso_instavel", "O peso ainda está mudando. Espere a balança parar.", 409, leitura
        )
    if Decimal(leitura["peso_kg"]) <= 0:
        raise ErroApi("peso_zero", "A balança está vazia. Coloque o prato e tente de novo.", 409)
    return leitura
