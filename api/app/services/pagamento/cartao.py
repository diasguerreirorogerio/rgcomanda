"""Cartão online: interface dos provedores e o provedor de teste.

O cliente paga numa página do próprio provedor (checkout hospedado): o RG
Comanda nunca vê número de cartão. Como no Pix, a confirmação vem só de
webhook ou consulta ao provedor, nunca do navegador. A notificação só diz
"olhe esta referência"; quem confirma é `consultar`."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal, Protocol

from fastapi import Request

from app.redis import get_redis
from app.services.pagamento.base import ErroPsp

StatusCartao = Literal["pendente", "paga", "recusada", "devolvida"]


@dataclass
class Checkout:
    referencia: str
    url: str
    expira_em: datetime


@dataclass
class ConsultaCartao:
    referencia: str
    status: StatusCartao
    valor_pago: Decimal | None = None
    pago_em: datetime | None = None
    bruto: dict[str, Any] = field(default_factory=dict)


class CartaoProvider(Protocol):
    nome: str

    async def criar_checkout(
        self,
        *,
        valor: Decimal,
        referencia: str,
        descricao: str,
        expira_s: int,
        url_retorno: str,
        url_notificacao: str,
    ) -> Checkout: ...

    async def consultar(self, referencia: str) -> ConsultaCartao: ...

    async def validar_webhook(self, request: Request, corpo: bytes) -> list[str]:
        """Confere a origem e devolve as referências notificadas (ou ErroPsp)."""
        ...

    async def estornar(self, referencia: str, valor: Decimal) -> None: ...

    async def testar(self) -> str: ...


def _k(ref: str) -> str:
    return f"rgcomanda:fakecartao:{ref}"


class FakeCartaoProvider:
    """Provedor de mentira (estado no Redis). Em APP_ENV=dev há uma rota que
    "paga" o checkout e segue o mesmo caminho do webhook real."""

    nome = "fake"

    def __init__(self, credenciais: dict[str, Any] | None = None) -> None:
        self.credenciais = credenciais or {}

    async def criar_checkout(
        self,
        *,
        valor: Decimal,
        referencia: str,
        descricao: str,
        expira_s: int,
        url_retorno: str,
        url_notificacao: str,
    ) -> Checkout:
        expira_em = datetime.now(UTC) + timedelta(seconds=expira_s)
        estado = {"status": "pendente", "valor": str(valor), "retorno": url_retorno}
        await get_redis().set(_k(referencia), json.dumps(estado), ex=7 * 86400)
        # Sem página de pagamento de verdade: volta direto para o cliente, que
        # vê o botão "simular pagamento" (só em dev).
        return Checkout(referencia=referencia, url=url_retorno, expira_em=expira_em)

    async def _estado(self, ref: str) -> dict[str, Any]:
        bruto = await get_redis().get(_k(ref))
        if not bruto:
            raise ErroPsp("Pagamento não encontrado no provedor de teste.")
        return json.loads(bruto)

    async def consultar(self, referencia: str) -> ConsultaCartao:
        e = await self._estado(referencia)
        return ConsultaCartao(
            referencia=referencia,
            status=e["status"],
            valor_pago=Decimal(e["valor"]) if e["status"] in ("paga", "devolvida") else None,
            pago_em=datetime.fromisoformat(e["pago_em"]) if e.get("pago_em") else None,
            bruto=e,
        )

    async def simular(self, referencia: str, aprovar: bool = True) -> None:
        e = await self._estado(referencia)
        if e["status"] != "pendente":
            raise ErroPsp(f"Pagamento está {e['status']}.")
        if aprovar:
            e.update(status="paga", pago_em=datetime.now(UTC).isoformat())
        else:
            e["status"] = "recusada"
        await get_redis().set(_k(referencia), json.dumps(e), ex=7 * 86400)

    async def validar_webhook(self, request: Request, corpo: bytes) -> list[str]:
        try:
            return [str(r) for r in json.loads(corpo).get("referencias", [])]
        except (ValueError, TypeError, AttributeError):
            raise ErroPsp("Notificação inválida.") from None

    async def estornar(self, referencia: str, valor: Decimal) -> None:
        e = await self._estado(referencia)
        if e["status"] != "paga":
            raise ErroPsp("Só pagamentos aprovados podem ser devolvidos.")
        e["status"] = "devolvida"
        await get_redis().set(_k(referencia), json.dumps(e), ex=7 * 86400)

    async def testar(self) -> str:
        await get_redis().ping()
        return "Provedor de teste pronto (nenhum dinheiro de verdade)."
