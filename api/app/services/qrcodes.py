"""QR Codes dos pontos de atendimento: token, PNG individual e folha A4 em PDF."""

import base64
import io
import secrets
from collections.abc import Sequence

import qrcode
from PIL import Image, ImageDraw, ImageFont
from qrcode.constants import ERROR_CORRECT_M
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.config import get_settings
from app.models import Loja, PontoAtendimento
from app.services.armazenamento import get_armazenamento

INSTRUCAO = "Aponte a câmera do celular para o código"
INSTRUCAO_2 = "e veja o cardápio e faça seu pedido"


def gerar_qr_token() -> str:
    """24 caracteres URL-safe (144 bits): impossível de adivinhar."""
    return secrets.token_urlsafe(18)


def url_do_ponto(ponto: PontoAtendimento) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/m/{ponto.qr_token}"


def _qr_imagem(conteudo: str, box: int = 10) -> Image.Image:
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=box, border=4)
    qr.add_data(conteudo)
    qr.make(fit=True)
    return qr.make_image(fill_color="black", back_color="white").get_image().convert("RGB")


def data_uri_png(conteudo: str) -> str:
    """QR Code como `data:image/png;base64,...`, para mostrar direto na tela."""
    buf = io.BytesIO()
    _qr_imagem(conteudo, box=6).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def png_do_ponto(ponto: PontoAtendimento) -> bytes:
    """QR com o nome do ponto embaixo, pronto para imprimir avulso."""
    qr = _qr_imagem(url_do_ponto(ponto))
    altura_texto = 70
    folha = Image.new("RGB", (qr.width, qr.height + altura_texto), "white")
    folha.paste(qr, (0, 0))
    desenho = ImageDraw.Draw(folha)
    fonte = ImageFont.load_default(size=36)
    desenho.text(
        (qr.width / 2, qr.height + altura_texto / 2 - 10),
        ponto.identificador,
        fill="black",
        font=fonte,
        anchor="mm",
    )
    saida = io.BytesIO()
    folha.save(saida, "PNG", optimize=True)
    return saida.getvalue()


async def ler_logo(loja: Loja) -> bytes | None:
    """Logo da loja, só se estiver no nosso armazenamento (nada de URL externa)."""
    if not loja.logo_url:
        return None
    try:
        return await get_armazenamento().ler(loja.logo_url)
    except Exception:  # sem logo o PDF continua saindo
        return None


def _logo(dados: bytes | None) -> ImageReader | None:
    if not dados:
        return None
    try:
        return ImageReader(Image.open(io.BytesIO(dados)).convert("RGBA"))
    except OSError:
        return None


# Grade 2 x 3 em A4 retrato: cartões de 105 x 99 mm.
COLUNAS, LINHAS = 2, 3
LARGURA_CARTAO = A4[0] / COLUNAS
ALTURA_CARTAO = A4[1] / LINHAS
LADO_QR = 58 * mm


def pdf_dos_pontos(
    loja: Loja, pontos: Sequence[PontoAtendimento], logo_dados: bytes | None = None
) -> bytes:
    s = get_settings()
    rodape = s.rodape
    logo = _logo(logo_dados)
    saida = io.BytesIO()
    pdf = canvas.Canvas(saida, pagesize=A4)
    pdf.setTitle(f"QR Codes · {loja.nome}")
    pdf.setAuthor(s.product_name)
    pdf.setCreator(rodape)

    por_pagina = COLUNAS * LINHAS
    for i, ponto in enumerate(pontos):
        if i and i % por_pagina == 0:
            pdf.showPage()
        if i % por_pagina == 0:
            _linhas_de_corte(pdf)
        posicao = i % por_pagina
        col, lin = posicao % COLUNAS, posicao // COLUNAS
        x0 = col * LARGURA_CARTAO
        y0 = A4[1] - (lin + 1) * ALTURA_CARTAO
        _cartao(pdf, x0, y0, loja, ponto, logo, rodape)
    pdf.showPage()
    pdf.save()
    return saida.getvalue()


def _linhas_de_corte(pdf: canvas.Canvas) -> None:
    pdf.saveState()
    pdf.setStrokeGray(0.75)
    pdf.setDash(3, 3)
    pdf.setLineWidth(0.5)
    for c in range(1, COLUNAS):
        pdf.line(c * LARGURA_CARTAO, 0, c * LARGURA_CARTAO, A4[1])
    for lin in range(1, LINHAS):
        pdf.line(0, lin * ALTURA_CARTAO, A4[0], lin * ALTURA_CARTAO)
    pdf.restoreState()


def _cartao(
    pdf: canvas.Canvas,
    x0: float,
    y0: float,
    loja: Loja,
    ponto: PontoAtendimento,
    logo: ImageReader | None,
    rodape: str,
) -> None:
    centro = x0 + LARGURA_CARTAO / 2
    topo = y0 + ALTURA_CARTAO

    y = topo - 11 * mm
    if logo is not None:
        pdf.drawImage(
            logo,
            centro - 5 * mm,
            y - 3 * mm,
            10 * mm,
            10 * mm,
            mask="auto",
            preserveAspectRatio=True,
            anchor="c",
        )
        y -= 9 * mm
    pdf.setFont("Helvetica", 10)
    pdf.drawCentredString(centro, y, loja.nome[:45])
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawCentredString(centro, y - 8 * mm, ponto.identificador[:24])

    # Com logo, o QR encolhe para caber no cartão de 99 mm.
    lado = LADO_QR if logo is None else 49 * mm
    qr = _qr_imagem(url_do_ponto(ponto), box=8)
    y_qr = y - 10 * mm - lado
    pdf.drawImage(ImageReader(qr), centro - lado / 2, y_qr, lado, lado)

    pdf.setFont("Helvetica", 8.5)
    pdf.drawCentredString(centro, y_qr - 3 * mm, INSTRUCAO)
    pdf.drawCentredString(centro, y_qr - 7 * mm, INSTRUCAO_2)
    pdf.setFont("Helvetica", 6.5)
    pdf.setFillGray(0.4)
    pdf.drawCentredString(centro, y0 + 4 * mm, rodape)
    pdf.setFillGray(0)
