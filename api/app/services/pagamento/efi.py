"""Provedor real: Efí (antiga Gerencianet), pela API Pix padrão do BACEN
(Pix Cob + webhook). Outros PSPs que seguem a mesma API entram copiando este
adapter e trocando URLs e autenticação.

Credenciais por loja (cifradas no banco): `client_id`, `client_secret`,
`certificado` (.p12 em base64, emitido no painel da Efí), `senha_certificado`
(opcional), `chave` (chave Pix da conta), `sandbox` (homologação) e
`webhook_hmac` (gerado pelo RG Comanda e exigido na URL do webhook).

A Efí exige mTLS em toda chamada. No webhook, usamos o modo
`x-skip-mtls-checking` com o segredo `hmac` na URL: a notificação só serve de
gatilho, e o pagamento é sempre confirmado consultando a cobrança."""

import base64
import hmac
import json
import os
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    pkcs12,
)
from fastapi import Request

from app.services.pagamento.base import Cobranca, Consulta, ErroPsp

URL_PRODUCAO = "https://pix.api.efipay.com.br"
URL_SANDBOX = "https://pix-h.api.efipay.com.br"


def _pem_do_p12(p12_b64: str, senha: str | None) -> tuple[str, str]:
    """Converte o .p12 em dois arquivos PEM temporários (cert e chave), 0600."""
    try:
        chave, cert, extras = pkcs12.load_key_and_certificates(
            base64.b64decode(p12_b64), senha.encode() if senha else None
        )
    except Exception:  # noqa: BLE001
        raise ErroPsp("Certificado .p12 inválido ou senha errada.") from None
    if chave is None or cert is None:
        raise ErroPsp("O certificado .p12 não tem chave privada.")
    pem_cert = cert.public_bytes(Encoding.PEM) + b"".join(
        c.public_bytes(Encoding.PEM) for c in (extras or [])
    )
    pem_chave = chave.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
    caminhos = []
    for conteudo in (pem_cert, pem_chave):
        fd, caminho = tempfile.mkstemp(prefix="rgc-efi-", suffix=".pem")
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(conteudo)
        caminhos.append(caminho)
    return caminhos[0], caminhos[1]


def _status(s: str) -> str:
    return {
        "ATIVA": "ativa",
        "CONCLUIDA": "paga",
        "REMOVIDA_PELO_USUARIO_RECEBEDOR": "removida",
        "REMOVIDA_PELO_PSP": "removida",
    }.get(s, "ativa")


class EfiPixProvider:
    nome = "efi"

    def __init__(
        self, credenciais: dict[str, Any], transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.c = credenciais
        self.base = URL_SANDBOX if credenciais.get("sandbox") else URL_PRODUCAO
        self._transport = transport
        self._token: str | None = None

    # --- HTTP ---------------------------------------------------------------------

    @asynccontextmanager
    async def _cliente(self) -> AsyncIterator[httpx.AsyncClient]:
        """Cliente HTTP com mTLS; os PEM temporários são apagados ao sair."""
        kwargs: dict[str, Any] = {"base_url": self.base, "timeout": 15}
        arquivos: tuple[str, str] | None = None
        if self._transport is not None:
            kwargs["transport"] = self._transport
        else:
            if not self.c.get("certificado"):
                raise ErroPsp("Envie o certificado .p12 da Efí.")
            arquivos = _pem_do_p12(self.c["certificado"], self.c.get("senha_certificado"))
            kwargs["cert"] = arquivos
        try:
            async with httpx.AsyncClient(**kwargs) as cli:
                yield cli
        finally:
            for caminho in arquivos or ():
                os.unlink(caminho)

    async def _autenticar(self, cli: httpx.AsyncClient) -> str:
        if self._token:
            return self._token
        basic = base64.b64encode(
            f"{self.c.get('client_id', '')}:{self.c.get('client_secret', '')}".encode()
        ).decode()
        r = await cli.post(
            "/oauth/token",
            json={"grant_type": "client_credentials"},
            headers={"Authorization": f"Basic {basic}"},
        )
        if r.status_code != 200:
            raise ErroPsp("A Efí recusou as credenciais (Client ID/Secret ou certificado).")
        self._token = r.json()["access_token"]
        return self._token

    async def _chamar(self, metodo: str, caminho: str, **kwargs: Any) -> dict[str, Any]:
        try:
            async with self._cliente() as cli:
                token = await self._autenticar(cli)
                r = await cli.request(
                    metodo,
                    caminho,
                    headers={"Authorization": f"Bearer {token}", **kwargs.pop("headers", {})},
                    **kwargs,
                )
        except httpx.HTTPError:
            raise ErroPsp("Sem resposta da Efí. Tente de novo.") from None
        if r.status_code >= 400:
            try:
                msg = r.json().get("mensagem") or r.json().get("detail") or r.text
            except ValueError:
                msg = r.text
            raise ErroPsp(f"Efí: {str(msg)[:200]}")
        return r.json() if r.content else {}

    # --- PixProvider -------------------------------------------------------------

    async def criar_cobranca(
        self, valor: Decimal, txid: str, expira_s: int, descricao: str
    ) -> Cobranca:
        if not self.c.get("chave"):
            raise ErroPsp("Cadastre a chave Pix da conta Efí.")
        corpo = {
            "calendario": {"expiracao": expira_s},
            "valor": {"original": f"{valor:.2f}"},
            "chave": self.c["chave"],
            "solicitacaoPagador": descricao[:140],
        }
        r = await self._chamar("PUT", f"/v2/cob/{txid}", json=corpo)
        copia = r.get("pixCopiaECola")
        if not copia and r.get("loc", {}).get("id"):
            qr = await self._chamar("GET", f"/v2/loc/{r['loc']['id']}/qrcode")
            copia = qr.get("qrcode")
        if not copia:
            raise ErroPsp("A Efí não devolveu o código Pix.")
        return Cobranca(
            txid=txid,
            copia_cola=copia,
            expira_em=datetime.now(UTC) + timedelta(seconds=expira_s),
        )

    async def consultar(self, txid: str) -> Consulta:
        r = await self._chamar("GET", f"/v2/cob/{txid}")
        pix = (r.get("pix") or [{}])[0]
        status = _status(r.get("status", ""))
        if pix.get("devolucoes"):
            status = "devolvida"
        pago_em = None
        if pix.get("horario"):
            pago_em = datetime.fromisoformat(pix["horario"].replace("Z", "+00:00"))
        return Consulta(
            txid=txid,
            status=status,  # type: ignore[arg-type]
            valor_pago=Decimal(pix["valor"]) if pix.get("valor") else None,
            pago_em=pago_em,
            end_to_end_id=pix.get("endToEndId"),
            bruto=r,
        )

    async def validar_webhook(self, request: Request, corpo: bytes) -> list[str]:
        esperado = str(self.c.get("webhook_hmac") or "")
        recebido = request.query_params.get("hmac", "")
        if not esperado or not hmac.compare_digest(esperado, recebido):
            raise ErroPsp("Webhook sem assinatura válida.")
        try:
            dados = json.loads(corpo or b"{}")
        except ValueError:
            raise ErroPsp("Notificação inválida.") from None
        # A Efí manda {"evento": "teste_webhook"} ao cadastrar: sem txid.
        return [str(p["txid"]) for p in dados.get("pix", []) if p.get("txid")]

    async def estornar(self, txid: str, valor: Decimal) -> None:
        consulta = await self.consultar(txid)
        if not consulta.end_to_end_id:
            raise ErroPsp("Pagamento sem identificador para devolução.")
        await self._chamar(
            "PUT",
            f"/v2/pix/{consulta.end_to_end_id}/devolucao/{txid[:35]}",
            json={"valor": f"{valor:.2f}"},
        )

    async def cancelar(self, txid: str) -> None:
        await self._chamar(
            "PATCH", f"/v2/cob/{txid}", json={"status": "REMOVIDA_PELO_USUARIO_RECEBEDOR"}
        )

    async def registrar_webhook(self, url: str) -> None:
        await self._chamar(
            "PUT",
            f"/v2/webhook/{self.c['chave']}",
            json={"webhookUrl": url},
            headers={"x-skip-mtls-checking": "true"},
        )

    async def testar(self) -> str:
        try:
            async with self._cliente() as cli:
                await self._autenticar(cli)
        except httpx.HTTPError:
            raise ErroPsp("Sem resposta da Efí. Tente de novo.") from None
        return "Credenciais da Efí aceitas."
