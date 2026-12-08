"""Admin de pontos de atendimento e QR Codes (PNG e PDF A4)."""

import io

import pytest
from httpx import AsyncClient
from PIL import Image
from pypdf import PdfReader
from sqlalchemy import select

from app.models import PontoAtendimento
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_ponto,
    criar_produto,
    criar_usuario,
    dono_logado,
    logar,
)

URL = "/api/admin/pontos"


async def test_crud_de_ponto(client: AsyncClient, db):
    loja, h = await dono_logado(client, db)
    r = await client.post(URL, json={"identificador": "  Mesa   7 "}, headers=h)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["identificador"] == "Mesa 7" and p["tipo"] == "mesa" and p["ativo"]
    assert len(p["qr_token"]) >= 22
    assert p["url"].endswith(f"/m/{p['qr_token']}")

    r = await client.post(URL, json={"identificador": "Mesa 7"}, headers=h)
    assert r.status_code == 409 and r.json()["erro"] == "identificador_em_uso"

    r = await client.patch(f"{URL}/{p['id']}", json={"ativo": False, "tipo": "balcao"}, headers=h)
    assert (r.json()["ativo"], r.json()["tipo"]) == (False, "balcao")

    r = await client.post(f"{URL}/{p['id']}/regenerar-token", headers=h)
    novo = r.json()["qr_token"]
    assert novo != p["qr_token"]
    assert (await client.get(f"/api/publico/{p['qr_token']}")).status_code == 404

    assert (await client.delete(f"{URL}/{p['id']}", headers=h)).status_code == 204
    assert (await client.get(URL, headers=h)).json() == []


async def test_lote_ordem_natural_e_sem_repetir(client: AsyncClient, db):
    _, h = await dono_logado(client, db)
    r = await client.post(
        f"{URL}/lote", json={"prefixo": "Mesa", "inicio": 1, "fim": 12}, headers=h
    )
    assert r.status_code == 201 and len(r.json()) == 12
    r = await client.post(
        f"{URL}/lote", json={"prefixo": "Mesa", "inicio": 10, "fim": 15}, headers=h
    )
    assert [p["identificador"] for p in r.json()] == ["Mesa 13", "Mesa 14", "Mesa 15"]
    await client.post(URL, json={"identificador": "Balcão", "tipo": "balcao"}, headers=h)
    nomes = [p["identificador"] for p in (await client.get(URL, headers=h)).json()]
    assert nomes[:3] == ["Mesa 01", "Mesa 02", "Mesa 03"] and nomes[-1] == "Balcão"
    assert len({p["qr_token"] for p in (await client.get(URL, headers=h)).json()}) == 16

    r = await client.post(f"{URL}/lote", json={"inicio": 5, "fim": 1}, headers=h)
    assert r.status_code == 422
    r = await client.post(f"{URL}/lote", json={"inicio": 1, "fim": 500}, headers=h)
    assert r.status_code == 422


async def test_nao_exclui_ponto_com_historico(client: AsyncClient, db):
    loja, h = await dono_logado(client, db)
    ponto = await criar_ponto(db, loja)
    prod = await criar_produto(db, loja, await criar_categoria(db, loja))
    r = await client.post(
        f"/api/publico/{ponto.qr_token}/pedidos",
        json={"itens": [{"produto_id": str(prod.id)}]},
        headers=chave(),
    )
    assert r.status_code == 201
    r = await client.delete(f"{URL}/{ponto.id}", headers=h)
    assert r.status_code == 409 and r.json()["erro"] == "ponto_com_historico"


async def test_qrcode_png(client: AsyncClient, db):
    loja, h = await dono_logado(client, db)
    ponto = await criar_ponto(db, loja, "Mesa 03")
    r = await client.get(f"{URL}/{ponto.id}/qrcode.png", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert "qrcode-mesa-03.png" in r.headers["content-disposition"]
    img = Image.open(io.BytesIO(r.content))
    assert img.format == "PNG" and img.width >= 300


async def test_qrcodes_pdf_a4(client: AsyncClient, db):
    loja, h = await dono_logado(client, db)
    await client.post(f"{URL}/lote", json={"prefixo": "Mesa", "inicio": 1, "fim": 7}, headers=h)
    inativa = await criar_ponto(db, loja, "Mesa 99", ativo=False)

    r = await client.get(f"{URL}/qrcodes.pdf", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    pdf = PdfReader(io.BytesIO(r.content))
    assert len(pdf.pages) == 2  # 6 por página
    pagina = pdf.pages[0]
    assert (round(float(pagina.mediabox.width)), round(float(pagina.mediabox.height))) == (595, 842)
    texto = pagina.extract_text()
    assert "Mesa 01" in texto and "Mesa 06" in texto and loja.nome in texto
    assert "Aponte a câmera" in texto and "RG Comanda" in texto
    assert "Mesa 99" not in "".join(p.extract_text() for p in pdf.pages)

    r = await client.get(f"{URL}/qrcodes.pdf", params={"ids": [str(inativa.id)]}, headers=h)
    pdf = PdfReader(io.BytesIO(r.content))
    assert len(pdf.pages) == 1 and "Mesa 99" in pdf.pages[0].extract_text()


async def test_pdf_sem_pontos(client: AsyncClient, db):
    _, h = await dono_logado(client, db)
    r = await client.get(f"{URL}/qrcodes.pdf", headers=h)
    assert r.status_code == 404 and r.json()["erro"] == "sem_pontos"


@pytest.mark.parametrize("perfil", ["caixa", "atendente", "cozinha"])
async def test_so_gerente_e_dono(client: AsyncClient, db, perfil):
    loja, _ = await dono_logado(client, db)
    u = await criar_usuario(db, loja, perfil)
    h = await logar(client, loja, u)
    assert (await client.get(URL, headers=h)).status_code == 403


async def test_isolamento_entre_lojas(client: AsyncClient, db):
    loja_a, h_a = await dono_logado(client, db)
    _, h_b = await dono_logado(client, db)
    ponto = await criar_ponto(db, loja_a)
    assert (await client.get(URL, headers=h_b)).json() == []
    for metodo, caminho in [
        ("PATCH", f"{URL}/{ponto.id}"),
        ("DELETE", f"{URL}/{ponto.id}"),
        ("POST", f"{URL}/{ponto.id}/regenerar-token"),
        ("GET", f"{URL}/{ponto.id}/qrcode.png"),
    ]:
        r = await client.request(metodo, caminho, json={"ativo": False}, headers=h_b)
        assert r.status_code == 404, caminho
    r = await client.get(f"{URL}/qrcodes.pdf", params={"ids": [str(ponto.id)]}, headers=h_b)
    assert r.status_code == 404
    await db.refresh(ponto)
    assert ponto.ativo and await db.scalar(select(PontoAtendimento.qr_token)) == ponto.qr_token
