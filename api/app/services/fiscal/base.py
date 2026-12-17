"""Interface para emissão fiscal (NFC-e).

O sistema monta os dados da nota (`montar_dados` em services/nfce.py) e o
adaptador fala com o emissor. Hoje há dois: `fake` (para testes e
homologação interna) e `apinotas` (a API de notas fiscais com ACBrLib).
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class ErroFiscal(Exception):
    """Falha de comunicação com o emissor (vale tentar de novo)."""


@dataclass
class ResultadoFiscal:
    # autorizada | rejeitada | processando
    status: str
    externo_id: str | None = None
    numero: int | None = None
    serie: int | None = None
    chave: str | None = None
    protocolo: str | None = None
    url_danfe: str | None = None
    mensagem: str | None = None
    bruto: dict[str, Any] = field(default_factory=dict)


class FiscalAdapter(ABC):
    nome: str = ""

    @abstractmethod
    async def emitir(self, sessao_id: str, dados: dict[str, Any]) -> ResultadoFiscal:
        """Emite a NFC-e de uma conta fechada."""

    @abstractmethod
    async def consultar(self, externo_id: str) -> ResultadoFiscal:
        """Consulta uma nota que ficou em processamento."""

    @abstractmethod
    async def cancelar(self, externo_id: str, motivo: str) -> ResultadoFiscal:
        """Cancela uma nota autorizada (status "cancelada" quando aceito)."""
