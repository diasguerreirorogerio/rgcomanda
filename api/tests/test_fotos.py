import io
from pathlib import Path

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.services.imagens import processar_imagem
from tests.fabrica import criar_categoria, criar_produto, dono_logado


def _imagem(
    fmt: str = "JPEG", tamanho=(1600, 1200), modo="RGB", exif: bytes | None = None
) -> bytes:
    cores = {"RGB": (200, 80, 20), "RGBA": (200, 80, 20, 128), "L": 128}
    img = Image.new(modo, tamanho, cores[modo])
    buf = io.BytesIO()
    kwargs = {"exif": exif} if exif else {}
    img.save(buf, fmt, **kwargs)
    return buf.getvalue()


def _arquivo(url: str) -> Path:
    return Path(get_settings().storage_path) / url.removeprefix("/api/arquivos/")


async def _produto(client, db):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    return loja, h, await criar_produto(db, loja, cat)


async def test_upload_gera_webp_800_e_200(client: AsyncClient, db: AsyncSession):
    loja, h, p = await _produto(client, db)
    r = await client.post(
        f"/api/admin/produtos/{p.id}/foto",
        files={"arquivo": ("foto.jpg", _imagem(), "image/jpeg")},
        headers=h,
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["foto_url"].startswith(f"/api/arquivos/{loja.id}/produtos/")
    assert corpo["foto_url"].endswith("-800.webp")
    assert corpo["foto_thumb_url"].endswith("-200.webp")

    grande = Image.open(_arquivo(corpo["foto_url"]))
    mini = Image.open(_arquivo(corpo["foto_thumb_url"]))
    assert grande.format == mini.format == "WEBP"
    assert grande.size == (800, 600)
    assert mini.size == (200, 150)

    # Servido pela própria API.
    r = await client.get(corpo["foto_url"])
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"


async def test_trocar_foto_apaga_a_anterior(client: AsyncClient, db: AsyncSession):
    _, h, p = await _produto(client, db)
    url = f"/api/admin/produtos/{p.id}/foto"
    primeira = (
        await client.post(url, files={"arquivo": ("a.png", _imagem("PNG"), "image/png")}, headers=h)
    ).json()
    segunda = (
        await client.post(
            url, files={"arquivo": ("b.webp", _imagem("WEBP"), "image/webp")}, headers=h
        )
    ).json()
    assert segunda["foto_url"] != primeira["foto_url"]
    assert not _arquivo(primeira["foto_url"]).exists()
    assert not _arquivo(primeira["foto_thumb_url"]).exists()
    assert _arquivo(segunda["foto_url"]).exists()

    r = await client.delete(url, headers=h)
    assert r.json()["foto_url"] is None
    assert not _arquivo(segunda["foto_url"]).exists()


async def test_excluir_produto_apaga_fotos(client: AsyncClient, db: AsyncSession):
    _, h, p = await _produto(client, db)
    foto = (
        await client.post(
            f"/api/admin/produtos/{p.id}/foto",
            files={"arquivo": ("a.jpg", _imagem(), "image/jpeg")},
            headers=h,
        )
    ).json()
    await client.delete(f"/api/admin/produtos/{p.id}", headers=h)
    assert not _arquivo(foto["foto_url"]).exists()


@pytest.mark.parametrize(
    ("nome", "conteudo", "tipo"),
    [
        ("x.txt", b"nao sou imagem", "text/plain"),
        ("x.gif", _imagem("GIF", (10, 10)), "image/gif"),
        # Extensão/tipo mentindo: o conteúdo é que manda.
        ("x.jpg", b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/jpeg"),
        ("x.jpg", _imagem()[:200], "image/jpeg"),  # truncada
        ("x.jpg", b"", "image/jpeg"),
    ],
)
async def test_recusa_arquivo_que_nao_e_imagem_aceita(
    client: AsyncClient, db: AsyncSession, nome: str, conteudo: bytes, tipo: str
):
    _, h, p = await _produto(client, db)
    r = await client.post(
        f"/api/admin/produtos/{p.id}/foto", files={"arquivo": (nome, conteudo, tipo)}, headers=h
    )
    assert r.status_code == 415, nome
    assert r.json()["erro"] == "imagem_invalida"


async def test_recusa_arquivo_acima_de_5mb(client: AsyncClient, db: AsyncSession):
    _, h, p = await _produto(client, db)
    grande = _imagem("PNG", (10, 10)) + b"\0" * (5 * 1024 * 1024)
    r = await client.post(
        f"/api/admin/produtos/{p.id}/foto",
        files={"arquivo": ("x.png", grande, "image/png")},
        headers=h,
    )
    assert r.status_code == 413 and r.json()["erro"] == "arquivo_grande"


def test_remove_exif_e_corrige_rotacao():
    img = Image.new("RGB", (400, 200), "red")
    exif = img.getexif()
    exif[0x0112] = 6  # Orientation: girar 90°
    exif[0x010F] = "CameraFabricante"
    buf = io.BytesIO()
    img.save(buf, "JPEG", exif=exif.tobytes())

    resultado = processar_imagem(buf.getvalue())
    saida = Image.open(io.BytesIO(resultado.grande))
    assert saida.size == (200, 400)  # rotacionada
    assert not saida.getexif()  # metadados removidos


def test_preserva_transparencia_de_png():
    resultado = processar_imagem(_imagem("PNG", (300, 300), "RGBA"))
    assert Image.open(io.BytesIO(resultado.grande)).mode == "RGBA"


def test_recusa_bomba_de_descompressao():
    from app.erros import ErroApi

    with pytest.raises(ErroApi) as e:
        processar_imagem(_imagem("PNG", (9000, 9000), "L"))
    assert e.value.codigo == "imagem_invalida"


async def test_arquivo_fora_da_pasta_nao_e_servido(client: AsyncClient):
    r = await client.get("/api/arquivos/../../etc/passwd")
    assert r.status_code == 404
