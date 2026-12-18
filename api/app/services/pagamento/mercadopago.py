"""Cartão online pelo Mercado Pago (Checkout Pro).

O RG Comanda cria uma "preferência" com o valor e uma referência própria
(`external_reference`); o cliente paga na página do Mercado Pago e volta para
a conta. Credenciais por loja (cifradas): `access_token` e, opcional,
`segredo_webhook` (a "assinatura secreta" das notificações no painel do
Mercado Pago). Com o segredo, a notificação sem assinatura válida é recusada.

A notificação traz só o id do pagamento: buscamos o pagamento e lemos a
referência. O status vale só o que a consulta à API devolve.

Não testado contra a conta real do Mercado Pago: segue a documentação
pública da API (preferências, pagamentos e assinatura `x-signature`)."""

import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from fastapi import Request

from app.services.pagamento.base import ErroPsp
from app.services.pagamento.cartao import Checkout, ConsultaCartao

URL_API = "https://api.mercadopago.com"
TIMEOUT_S = 15


def _data(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None


class MercadoPagoProvider:
    nome = "mercadopago"

    def __init__(
        self, credenciais: dict[str, Any], transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.token = str(credenciais.get("access_token") or "")
        self.segredo = str(credenciais.get("segredo_webhook") or "")
        self.transport = transport

    async def _req(
        self, metodo: str, caminho: str, headers: dict[str, str] | None = None, **kwargs: Any
    ) -> Any:
        if not self.token:
            raise ErroPsp("Informe o access token do Mercado Pago.")
        try:
            async with httpx.AsyncClient(
                base_url=URL_API, timeout=TIMEOUT_S, transport=self.transport
            ) as cli:
                r = await cli.request(
                    metodo,
                    caminho,
                    headers={**(headers or {}), "Authorization": f"Bearer {self.token}"},
                    **kwargs,
                )
        except httpx.HTTPError:
            raise ErroPsp("O Mercado Pago não respondeu. Tente de novo.") from None
        if r.status_code in (401, 403):
            raise ErroPsp("O Mercado Pago recusou o access token.")
        if r.status_code >= 400:
            try:
                msg = r.json().get("message")
            except ValueError:
                msg = None
            raise ErroPsp(f"Mercado Pago: {msg or f'erro {r.status_code}'}.")
        return r.json()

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
        agora = datetime.now(UTC)
        expira_em = agora + timedelta(seconds=expira_s)
        corpo = {
            "items": [
                {
                    "title": descricao[:250],
                    "quantity": 1,
                    "currency_id": "BRL",
                    "unit_price": float(valor),
                }
            ],
            "external_reference": referencia,
            "notification_url": url_notificacao,
            "back_urls": {"success": url_retorno, "pending": url_retorno, "failure": url_retorno},
            "auto_return": "approved",
            # Só cartão (crédito, débito, pré-pago): Pix e boleto têm fluxo próprio.
            "payment_methods": {
                "excluded_payment_types": [
                    {"id": "ticket"},
                    {"id": "bank_transfer"},
                    {"id": "atm"},
                ],
                "installments": 1,
            },
            "binary_mode": True,
            "expires": True,
            "expiration_date_from": agora.isoformat(timespec="milliseconds"),
            "expiration_date_to": expira_em.isoformat(timespec="milliseconds"),
            "statement_descriptor": "RGCOMANDA",
        }
        dados = await self._req("POST", "/checkout/preferences", json=corpo)
        url = dados.get("init_point")
        if not url:
            raise ErroPsp("O Mercado Pago não devolveu o link de pagamento.")
        return Checkout(referencia=referencia, url=url, expira_em=expira_em)

    async def _pagamentos(self, referencia: str) -> list[dict[str, Any]]:
        dados = await self._req(
            "GET",
            "/v1/payments/search",
            params={
                "external_reference": referencia,
                "sort": "date_created",
                "criteria": "desc",
            },
        )
        return list(dados.get("results") or [])

    async def consultar(self, referencia: str) -> ConsultaCartao:
        pagamentos = await self._pagamentos(referencia)
        for p in pagamentos:
            if p.get("status") == "approved":
                return ConsultaCartao(
                    referencia=referencia,
                    status="paga",
                    valor_pago=Decimal(str(p.get("transaction_amount"))),
                    pago_em=_data(p.get("date_approved")),
                    bruto={"id": p.get("id"), "status": p.get("status")},
                )
        for p in pagamentos:
            if p.get("status") in ("refunded", "charged_back"):
                return ConsultaCartao(referencia, "devolvida", bruto={"id": p.get("id")})
        if pagamentos and all(p.get("status") in ("rejected", "cancelled") for p in pagamentos):
            return ConsultaCartao(referencia, "recusada", bruto={"id": pagamentos[0].get("id")})
        return ConsultaCartao(referencia, "pendente")

    def _assinatura_ok(self, request: Request, data_id: str) -> bool:
        partes = dict(
            p.strip().split("=", 1)
            for p in request.headers.get("x-signature", "").split(",")
            if "=" in p
        )
        ts, v1 = partes.get("ts"), partes.get("v1")
        if not ts or not v1:
            return False
        manifesto = f"id:{data_id.lower()};"
        if rid := request.headers.get("x-request-id"):
            manifesto += f"request-id:{rid};"
        manifesto += f"ts:{ts};"
        esperado = hmac.new(self.segredo.encode(), manifesto.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(esperado, v1)

    async def validar_webhook(self, request: Request, corpo: bytes) -> list[str]:
        tipo = request.query_params.get("type") or request.query_params.get("topic")
        data_id = request.query_params.get("data.id") or request.query_params.get("id")
        if not data_id:
            try:
                dados = json.loads(corpo or b"{}")
                tipo = tipo or dados.get("type")
                data_id = str((dados.get("data") or {}).get("id") or "")
            except (ValueError, AttributeError):
                raise ErroPsp("Notificação inválida.") from None
        if tipo not in (None, "payment") or not data_id:
            return []
        if self.segredo and not self._assinatura_ok(request, data_id):
            raise ErroPsp("Assinatura da notificação inválida.")
        p = await self._req("GET", f"/v1/payments/{data_id}")
        ref = p.get("external_reference")
        return [str(ref)] if ref else []

    async def estornar(self, referencia: str, valor: Decimal) -> None:
        for p in await self._pagamentos(referencia):
            if p.get("status") == "approved":
                await self._req(
                    "POST",
                    f"/v1/payments/{p['id']}/refunds",
                    json={"amount": float(valor)},
                    headers={"X-Idempotency-Key": f"estorno-{referencia}"},
                )
                return
        raise ErroPsp("Não achei um pagamento aprovado para devolver.")

    async def testar(self) -> str:
        dados = await self._req("GET", "/users/me")
        return f"Conectado à conta {dados.get('nickname') or dados.get('id')} do Mercado Pago."
