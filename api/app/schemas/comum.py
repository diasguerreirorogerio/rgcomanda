from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Any

from pydantic import AfterValidator, BeforeValidator, Field

CENTAVO = Decimal("0.01")


def arredondar(valor: Decimal) -> Decimal:
    """Arredondamento half-up em 2 casas (convenção do projeto)."""
    return valor.quantize(CENTAVO, rounding=ROUND_HALF_UP)


def _sem_float(v: Any) -> Any:
    # Float binário não representa centavos com exatidão: dinheiro vem como texto.
    if isinstance(v, float):
        raise ValueError('envie valores em dinheiro como texto, ex.: "12.50"')
    return v


# Dinheiro: Decimal com até 2 casas, nunca float. No JSON sai como string ("12.50").
Dinheiro = Annotated[
    Decimal,
    BeforeValidator(_sem_float),
    Field(ge=0, max_digits=12, decimal_places=2),
    AfterValidator(arredondar),
]
