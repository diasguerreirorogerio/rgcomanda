"""Interface dos provedores Pix (PSP). Um adapter por provedor; o resto do
sistema só conhece `PixProvider`.

Regra de ouro: pagamento só é confirmado por webhook ou consulta ao PSP,
nunca pelo navegador. O webhook só diz "olhe este txid"; quem confirma é a
consulta (`consultar`)."""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, Protocol

from fastapi import Request

StatusCobranca = Literal["ativa", "paga", "removida", "devolvida"]


@dataclass
class Cobranca:
    txid: str
    copia_cola: str
    expira_em: datetime
    qr_base64: str | None = None  # quando o PSP já devolve a imagem


@dataclass
class Consulta:
    txid: str
    status: StatusCobranca
    valor_pago: Decimal | None = None
    pago_em: datetime | None = None
    end_to_end_id: str | None = None
    bruto: dict[str, Any] = field(default_factory=dict)


class ErroPsp(Exception):
    """Falha de comunicação ou recusa do PSP (mensagem legível)."""


class PixProvider(Protocol):
    nome: str

    async def criar_cobranca(
        self, valor: Decimal, txid: str, expira_s: int, descricao: str
    ) -> Cobranca: ...

    async def consultar(self, txid: str) -> Consulta: ...

    async def validar_webhook(self, request: Request, corpo: bytes) -> list[str]:
        """Confere a origem e devolve os txids notificados (ou ErroPsp)."""
        ...

    async def estornar(self, txid: str, valor: Decimal) -> None: ...

    async def cancelar(self, txid: str) -> None: ...

    async def testar(self) -> str:
        """Verifica credenciais; devolve uma mensagem curta de sucesso."""
        ...
