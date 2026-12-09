"""Interface para emissão fiscal (NFC-e). Fora do escopo da versão 1.

Mantida aqui para que a emissão entre depois sem mudar o restante do sistema.
"""

from abc import ABC, abstractmethod
from typing import Any


class FiscalAdapter(ABC):
    @abstractmethod
    async def emitir(self, sessao_id: str, dados: dict[str, Any]) -> dict[str, Any]:
        """Emite o documento fiscal de uma sessão fechada."""

    @abstractmethod
    async def cancelar(self, documento_id: str, motivo: str) -> dict[str, Any]:
        """Cancela um documento fiscal emitido."""
