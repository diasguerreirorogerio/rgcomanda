"""Emissor fiscal de mentira: autoriza na hora, com chave e número inventados.

Serve para testes e para a loja ver o fluxo antes de ligar o emissor real.
Uma observação com a palavra REJEITAR faz a nota ser rejeitada (para testar
a tela de erro)."""

import hashlib
from typing import Any

from app.services.fiscal.base import FiscalAdapter, ResultadoFiscal


def _chave(semente: str) -> str:
    digitos = str(int(hashlib.sha256(semente.encode()).hexdigest(), 16))
    return digitos[:44].rjust(44, "0")


class FakeFiscal(FiscalAdapter):
    nome = "fake"

    async def emitir(self, sessao_id: str, dados: dict[str, Any]) -> ResultadoFiscal:
        if "REJEITAR" in (dados.get("observacao") or ""):
            return ResultadoFiscal(status="rejeitada", mensagem="Rejeição de teste.")
        chave = _chave(sessao_id)
        return ResultadoFiscal(
            status="autorizada",
            externo_id=f"fake-{sessao_id}",
            numero=int(chave[-6:]) or 1,
            serie=int(dados.get("serie") or 1),
            chave=chave,
            protocolo=chave[:15],
            url_danfe=None,
            mensagem="Autorizada (emissor de teste, sem valor fiscal).",
        )

    async def consultar(self, externo_id: str) -> ResultadoFiscal:
        return ResultadoFiscal(status="autorizada", externo_id=externo_id)

    async def cancelar(self, externo_id: str, motivo: str) -> ResultadoFiscal:
        return ResultadoFiscal(status="cancelada", externo_id=externo_id, mensagem=motivo)
