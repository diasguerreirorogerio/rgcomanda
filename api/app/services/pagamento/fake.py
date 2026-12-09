"""PSP de mentira para desenvolvimento e testes.

As cobranças ficam no Redis (a API e o worker enxergam o mesmo estado). Em
APP_ENV=dev há uma rota que "paga" a cobrança e dispara o mesmo caminho do
webhook real (consulta e confirmação)."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import Request

from app.redis import get_redis
from app.services.pagamento.base import Cobranca, Consulta, ErroPsp
from app.services.pagamento.brcode import brcode_estatico

CHAVE_FAKE = "pix-fake@rgcomanda.dev"


def _k(txid: str) -> str:
    return f"rgcomanda:fakepix:{txid}"


class FakePixProvider:
    nome = "fake"

    def __init__(self, credenciais: dict | None = None) -> None:
        self.credenciais = credenciais or {}

    async def criar_cobranca(
        self, valor: Decimal, txid: str, expira_s: int, descricao: str
    ) -> Cobranca:
        expira_em = datetime.now(UTC) + timedelta(seconds=expira_s)
        estado = {"status": "ativa", "valor": str(valor), "expira_em": expira_em.isoformat()}
        await get_redis().set(_k(txid), json.dumps(estado), ex=7 * 86400)
        copia = brcode_estatico(
            chave=CHAVE_FAKE, nome="RG COMANDA TESTE", cidade="SAO PAULO", valor=valor, txid=txid
        )
        return Cobranca(txid=txid, copia_cola=copia, expira_em=expira_em)

    async def _estado(self, txid: str) -> dict:
        bruto = await get_redis().get(_k(txid))
        if not bruto:
            raise ErroPsp("Cobrança não encontrada no PSP de teste.")
        return json.loads(bruto)

    async def consultar(self, txid: str) -> Consulta:
        e = await self._estado(txid)
        pago_em = datetime.fromisoformat(e["pago_em"]) if e.get("pago_em") else None
        return Consulta(
            txid=txid,
            status=e["status"],
            valor_pago=Decimal(e["valor"]) if e["status"] in ("paga", "devolvida") else None,
            pago_em=pago_em,
            end_to_end_id=e.get("e2e"),
            bruto=e,
        )

    async def simular_pagamento(self, txid: str) -> None:
        e = await self._estado(txid)
        if e["status"] != "ativa":
            raise ErroPsp(f"Cobrança está {e['status']}.")
        e.update(status="paga", pago_em=datetime.now(UTC).isoformat(), e2e=f"E{txid[:31]}")
        await get_redis().set(_k(txid), json.dumps(e), ex=7 * 86400)

    async def validar_webhook(self, request: Request, corpo: bytes) -> list[str]:
        try:
            dados = json.loads(corpo)
            return [str(p["txid"]) for p in dados.get("pix", []) if p.get("txid")]
        except (ValueError, TypeError, KeyError):
            raise ErroPsp("Notificação inválida.") from None

    async def estornar(self, txid: str, valor: Decimal) -> None:
        e = await self._estado(txid)
        if e["status"] != "paga":
            raise ErroPsp("Só cobranças pagas podem ser devolvidas.")
        e["status"] = "devolvida"
        await get_redis().set(_k(txid), json.dumps(e), ex=7 * 86400)

    async def cancelar(self, txid: str) -> None:
        e = await self._estado(txid)
        if e["status"] == "ativa":
            e["status"] = "removida"
            await get_redis().set(_k(txid), json.dumps(e), ex=7 * 86400)

    async def testar(self) -> str:
        await get_redis().ping()
        return "PSP de teste pronto (nenhum dinheiro de verdade)."
