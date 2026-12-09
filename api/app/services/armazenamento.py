"""Armazenamento de arquivos enviados (fotos de produto, logos).

Backend local: grava em `STORAGE_PATH` e a API serve em `/api/arquivos/...`.
Backend S3 (`STORAGE_BACKEND=s3`): qualquer serviço compatível (AWS S3,
Cloudflare R2, Backblaze B2, MinIO, DigitalOcean Spaces). Os arquivos ficam
públicos para leitura; a URL vem de `S3_PUBLIC_URL` (CDN) ou do endpoint.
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

    async def ler(self, url: str) -> bytes | None:
        """Conteúdo de um arquivo deste armazenamento (None se não for dele)."""
        ...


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

    async def ler(self, url: str) -> bytes | None:
        if not url.startswith(f"{URL_BASE}/"):
            return None
        try:
            alvo = self._caminho_seguro(url.removeprefix(f"{URL_BASE}/"))
        except ValueError:
            return None
        if not alvo.is_file():
            return None
        return await asyncio.to_thread(alvo.read_bytes)


class ArmazenamentoS3:
    def __init__(
        self,
        *,
        bucket: str,
        endpoint: str = "",
        access_key: str = "",
        secret_key: str = "",
        regiao: str = "us-east-1",
        url_publica: str = "",
    ) -> None:
        import boto3  # import tardio: só quem usa S3 paga o custo

        self.bucket = bucket
        self.cliente = boto3.client(
            "s3",
            endpoint_url=endpoint or None,
            aws_access_key_id=access_key or None,
            aws_secret_access_key=secret_key or None,
            region_name=regiao,
        )
        base = url_publica or (
            f"{endpoint.rstrip('/')}/{bucket}"
            if endpoint
            else f"https://{bucket}.s3.{regiao}.amazonaws.com"
        )
        self.url_base = base.rstrip("/")

    async def salvar(self, caminho: str, dados: bytes, content_type: str) -> str:
        if ".." in caminho.split("/"):
            raise ValueError("caminho inválido")
        await asyncio.to_thread(
            self.cliente.put_object,
            Bucket=self.bucket,
            Key=caminho,
            Body=dados,
            ContentType=content_type,
            CacheControl="public, max-age=31536000, immutable",
        )
        return f"{self.url_base}/{caminho}"

    async def remover(self, url: str) -> None:
        if not url.startswith(f"{self.url_base}/"):
            return
        chave = url.removeprefix(f"{self.url_base}/")
        await asyncio.to_thread(self.cliente.delete_object, Bucket=self.bucket, Key=chave)

    async def ler(self, url: str) -> bytes | None:
        if not url.startswith(f"{self.url_base}/"):
            return None
        chave = url.removeprefix(f"{self.url_base}/")

        def _baixar() -> bytes | None:
            try:
                return self.cliente.get_object(Bucket=self.bucket, Key=chave)["Body"].read()
            except self.cliente.exceptions.NoSuchKey:
                return None

        return await asyncio.to_thread(_baixar)


_s3: ArmazenamentoS3 | None = None


def get_armazenamento() -> Armazenamento:
    global _s3
    s = get_settings()
    if s.storage_backend == "local":
        return ArmazenamentoLocal(s.storage_path)
    if not s.s3_bucket:
        raise RuntimeError("Defina S3_BUCKET para usar STORAGE_BACKEND=s3.")
    if _s3 is None:
        _s3 = ArmazenamentoS3(
            bucket=s.s3_bucket,
            endpoint=s.s3_endpoint,
            access_key=s.s3_access_key,
            secret_key=s.s3_secret_key,
            regiao=s.s3_region,
            url_publica=s.s3_public_url,
        )
    return _s3
