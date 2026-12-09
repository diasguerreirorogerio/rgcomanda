"""Armazenamento de arquivos enviados (fotos de produto, logos).

Backend local: grava em `STORAGE_PATH` e a API serve em `/api/arquivos/...`.
O backend S3 é escolhido por `STORAGE_BACKEND=s3` (ainda não implementado).
"""

import asyncio
from pathlib import Path
from typing import Protocol

from app.config import get_settings

URL_BASE = "/api/arquivos"


class Armazenamento(Protocol):
    async def salvar(self, caminho: str, dados: bytes, content_type: str) -> str:
        """Grava e devolve a URL pública."""
        ...

    async def remover(self, url: str) -> None: ...


class ArmazenamentoLocal:
    def __init__(self, raiz: str | Path) -> None:
        self.raiz = Path(raiz).resolve()

    def _caminho_seguro(self, relativo: str) -> Path:
        destino = (self.raiz / relativo).resolve()
        if not destino.is_relative_to(self.raiz):
            raise ValueError("caminho fora do armazenamento")
        return destino

    async def salvar(self, caminho: str, dados: bytes, content_type: str) -> str:
        destino = self._caminho_seguro(caminho)

        def _gravar() -> None:
            destino.parent.mkdir(parents=True, exist_ok=True)
            temporario = destino.with_suffix(destino.suffix + ".tmp")
            temporario.write_bytes(dados)
            temporario.replace(destino)

        await asyncio.to_thread(_gravar)
        return f"{URL_BASE}/{caminho}"

    async def remover(self, url: str) -> None:
        if not url.startswith(f"{URL_BASE}/"):
            return
        try:
            alvo = self._caminho_seguro(url.removeprefix(f"{URL_BASE}/"))
        except ValueError:
            return
        await asyncio.to_thread(alvo.unlink, missing_ok=True)


def get_armazenamento() -> Armazenamento:
    s = get_settings()
    if s.storage_backend == "local":
        return ArmazenamentoLocal(s.storage_path)
    raise NotImplementedError("STORAGE_BACKEND=s3 ainda não foi implementado; use 'local'.")
