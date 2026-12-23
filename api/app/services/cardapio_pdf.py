"""Cardápio em PDF (A4, duas colunas) para imprimir e deixar na mesa ou no balcão."""

import io
import re
from datetime import datetime
from decimal import Decimal
from typing import Any
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from reportlab.lib.colors import Color, HexColor, black
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    BaseDocTemplate,
    CondPageBreak,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from app.config import get_settings
from app.models import Loja

MARGEM = 14 * mm
ENTRE_COLUNAS = 8 * mm
TOPO = 24 * mm
BASE = 14 * mm
LARGURA = (A4[0] - 2 * MARGEM - ENTRE_COLUNAS) / 2


def _texto(v: str | None) -> str:
    """As fontes padrão do PDF não têm emoji: o que não existe nelas sai."""
    limpo = (v or "").encode("cp1252", "ignore").decode("cp1252")
    return " ".join(limpo.split())


def _html(v: str | None) -> str:
    return escape(_texto(v))


def _reais(v: str) -> str:
    inteiro, centavos = f"{Decimal(v):.2f}".split(".")
    return f"R$ {re.sub(r'(?<=\d)(?=(\d{3})+$)', '.', inteiro)},{centavos}"


def _cor(loja: Loja) -> Color:
    """A cor da loja, escurecida se for clara demais para ler no papel."""
    try:
        cor = HexColor(loja.cor_primaria)
    except ValueError:
        return black
    while 0.299 * cor.red + 0.587 * cor.green + 0.114 * cor.blue > 0.5:
        cor = Color(cor.red * 0.85, cor.green * 0.85, cor.blue * 0.85)
    return cor


def _produto(p: dict[str, Any], com_descricao: bool) -> Table:
    nome = ParagraphStyle("nome", fontName="Helvetica-Bold", fontSize=10, leading=12)
    preco = ParagraphStyle("preco", parent=nome, alignment=2)
    desc = ParagraphStyle(
        "desc", fontName="Helvetica", fontSize=8.5, leading=10.5, textColor=HexColor("#444444")
    )
    esquerda = [Paragraph(_html(p["nome"]), nome)]
    if com_descricao and _texto(p["descricao"]):
        esquerda.append(Paragraph(_html(p["descricao"]), desc))
    if p.get("serve_pessoas"):
        n = p["serve_pessoas"]
        esquerda.append(Paragraph(f"Serve {n} {'pessoa' if n == 1 else 'pessoas'}", desc))
    valor = _reais(p["preco"]) + ("/kg" if p["unidade"] == "kg" else "")
    t = Table([[esquerda, Paragraph(valor, preco)]], colWidths=[LARGURA - 27 * mm, 27 * mm])
    t.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return t


def pdf_do_cardapio(
    loja: Loja, estrutura: dict[str, Any], *, com_descricao: bool = True
) -> bytes | None:
    """`estrutura` é a do cardápio público. Produto esgotado fica de fora.
    Sem nenhum produto para mostrar, devolve None."""
    s = get_settings()
    cor = _cor(loja)
    titulo = ParagraphStyle(
        "cat", fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=cor, spaceAfter=3
    )
    hora = ParagraphStyle("hora", fontName="Helvetica-Oblique", fontSize=8.5, leading=11)
    corpo: list[Any] = []
    for c in estrutura["categorias"]:
        produtos = [_produto(p, com_descricao) for p in c["produtos"] if p["disponivel"]]
        if not produtos:
            continue
        cabeca = [Paragraph(_html(c["nome"]), titulo)]
        if h := c["horario_disponivel"]:
            cabeca.append(Paragraph(f"Das {h['inicio']} às {h['fim']}", hora))
        # O nome da categoria nunca fica sozinho no fim da coluna.
        corpo += [CondPageBreak(30 * mm), KeepTogether([*cabeca, produtos[0]]), *produtos[1:]]
        corpo.append(Spacer(1, 5 * mm))
    if not corpo:
        return None

    hoje = datetime.now(ZoneInfo(loja.fuso)).strftime("%d/%m/%Y")

    def moldura(pdf: canvas.Canvas, _: Any) -> None:
        pdf.saveState()
        pdf.setFillColor(cor)
        pdf.setFont("Helvetica-Bold", 18)
        pdf.drawCentredString(A4[0] / 2, A4[1] - 15 * mm, _texto(loja.nome)[:50])
        pdf.setStrokeColor(cor)
        pdf.line(MARGEM, A4[1] - 19 * mm, A4[0] - MARGEM, A4[1] - 19 * mm)
        pdf.setFillGray(0.4)
        pdf.setFont("Helvetica", 7)
        pdf.drawString(MARGEM, 8 * mm, f"Preços de {hoje}, sujeitos a alteração")
        pdf.drawRightString(A4[0] - MARGEM, 8 * mm, _texto(s.rodape))
        pdf.restoreState()

    saida = io.BytesIO()
    doc = BaseDocTemplate(
        saida, pagesize=A4, title=f"Cardápio · {loja.nome}", author=s.product_name
    )
    altura = A4[1] - TOPO - BASE
    quadros = [
        Frame(
            MARGEM + i * (LARGURA + ENTRE_COLUNAS),
            BASE,
            LARGURA,
            altura,
            leftPadding=0,
            rightPadding=0,
            topPadding=0,
            bottomPadding=0,
        )
        for i in (0, 1)
    ]
    doc.addPageTemplates(PageTemplate(id="duas", frames=quadros, onPage=moldura))
    doc.build(corpo)
    return saida.getvalue()
