"""Processamento de imagens enviadas: valida, corrige rotação, remove
metadados (EXIF/GPS) e gera WebP de 800 px e 200 px."""

import io
import warnings
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

from app.erros import ErroApi

TAMANHO_MAXIMO = 5 * 1024 * 1024
FORMATOS_ACEITOS = {"JPEG", "PNG", "WEBP"}
LADO_GRANDE = 800
LADO_MINIATURA = 200
_MAX_PIXELS = 40_000_000  # ~ 8000 x 5000; acima disso recusamos (bomba de descompressão)

_INVALIDA = ErroApi(
    "imagem_invalida",
    "Envie uma imagem JPEG, PNG ou WebP.",
    415,
    {"formatos": ["jpeg", "png", "webp"]},
)


@dataclass(frozen=True)
class ImagemProcessada:
    grande: bytes
    miniatura: bytes


def _abrir(dados: bytes) -> Image.Image:
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            img = Image.open(io.BytesIO(dados))
            if img.format not in FORMATOS_ACEITOS:
                raise _INVALIDA
            if img.width * img.height > _MAX_PIXELS:
                raise _INVALIDA
            img.verify()
            # verify() inutiliza o objeto: reabre para processar de fato.
            img = Image.open(io.BytesIO(dados))
            img.load()
            return img
        except ErroApi:
            raise
        except (
            UnidentifiedImageError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
            OSError,
            SyntaxError,
            ValueError,
        ):
            raise _INVALIDA from None


def _webp(img: Image.Image, lado: int) -> bytes:
    copia = img.copy()
    copia.thumbnail((lado, lado), Image.Resampling.LANCZOS)
    saida = io.BytesIO()
    copia.save(saida, "WEBP", quality=82, method=4)
    return saida.getvalue()


def processar_imagem(dados: bytes) -> ImagemProcessada:
    """Síncrono e pesado em CPU: chame via `asyncio.to_thread`."""
    if len(dados) > TAMANHO_MAXIMO:
        raise ErroApi(
            "arquivo_grande",
            "A imagem deve ter no máximo 5 MB.",
            413,
            {"max_bytes": TAMANHO_MAXIMO},
        )
    if not dados:
        raise _INVALIDA
    img = ImageOps.exif_transpose(_abrir(dados))
    tem_transparencia = img.mode in ("RGBA", "LA") or (
        img.mode == "P" and "transparency" in img.info
    )
    img = img.convert("RGBA" if tem_transparencia else "RGB")
    return ImagemProcessada(grande=_webp(img, LADO_GRANDE), miniatura=_webp(img, LADO_MINIATURA))
