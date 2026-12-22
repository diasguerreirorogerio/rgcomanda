"""Conferência de cartões e repasses.

Compara o que a maquininha, o checkout de cartão online, o iFood e os outros
apps deveriam pagar (vendas × taxa, na data prevista pelo prazo) com o que de
fato caiu na conta (repasses lançados à mão ou importados de CSV do extrato).

Taxa e prazo são da loja, por forma de pagamento (config `conferencia`). Crédito
parcelado entra pelo prazo informado (como venda antecipada): a conferência é
por dia e por forma, não por parcela.
"""

import csv
import io
import re
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, Pagamento, RepasseRecebido
from app.models.extras import ORIGENS_REPASSE
from app.schemas.comum import arredondar
from app.services.relatorios import Periodo

ZERO = Decimal("0.00")
NOMES = {
    "credito": "Crédito",
    "debito": "Débito",
    "voucher": "Voucher",
    "cartao_online": "Cartão online",
    "ifood": "iFood",
    "app_delivery": "Outros apps",
}
PADRAO: dict[str, dict[str, Any]] = {
    "credito": {"taxa_pct": "0.00", "prazo_dias": 30},
    "debito": {"taxa_pct": "0.00", "prazo_dias": 1},
    "voucher": {"taxa_pct": "0.00", "prazo_dias": 30},
    "cartao_online": {"taxa_pct": "0.00", "prazo_dias": 30},
    "ifood": {"taxa_pct": "0.00", "prazo_dias": 30},
    "app_delivery": {"taxa_pct": "0.00", "prazo_dias": 30},
}
MAX_PRAZO = 120


def taxas(loja: Loja) -> dict[str, dict[str, Any]]:
    salvo = (loja.config or {}).get("conferencia") or {}
    return {o: {**PADRAO[o], **(salvo.get(o) or {})} for o in ORIGENS_REPASSE}


def _dia_local(quando: datetime, fuso: str) -> date:
    return quando.astimezone(ZoneInfo(fuso)).date()


async def relatorio(db: AsyncSession, loja: Loja, p: Periodo) -> dict[str, Any]:
    """Por dia previsto de repasse e forma: bruto, taxa, líquido previsto,
    recebido e diferença (recebido − previsto)."""
    cfg = taxas(loja)
    maior_prazo = max(int(c["prazo_dias"]) for c in cfg.values())
    inicio_vendas = datetime.combine(
        p.de - timedelta(days=maior_prazo), time.min, ZoneInfo(loja.fuso)
    ).astimezone(UTC)
    pagamentos = await db.execute(
        select(Pagamento.metodo, Pagamento.valor, Pagamento.pago_em, Pagamento.criado_em).where(
            Pagamento.loja_id == loja.id,
            Pagamento.status == "pago",
            Pagamento.metodo.in_(ORIGENS_REPASSE),
            func.coalesce(Pagamento.pago_em, Pagamento.criado_em) >= inicio_vendas,
            func.coalesce(Pagamento.pago_em, Pagamento.criado_em) < p.fim,
        )
    )
    chave = tuple[date, str]
    previsto: dict[chave, dict[str, Any]] = defaultdict(
        lambda: {"vendas": 0, "bruto": ZERO, "taxa": ZERO}
    )
    for metodo, valor, pago_em, criado_em in pagamentos:
        c = cfg[metodo]
        dia = _dia_local(pago_em or criado_em, loja.fuso) + timedelta(days=int(c["prazo_dias"]))
        if not p.de <= dia <= p.ate:
            continue
        linha = previsto[(dia, metodo)]
        linha["vendas"] += 1
        linha["bruto"] += valor
        linha["taxa"] += valor * Decimal(str(c["taxa_pct"])) / 100

    recebido: dict[chave, Decimal] = defaultdict(lambda: ZERO)
    repasses = list(
        await db.scalars(
            select(RepasseRecebido)
            .where(
                RepasseRecebido.loja_id == loja.id,
                RepasseRecebido.data >= p.de,
                RepasseRecebido.data <= p.ate,
            )
            .order_by(RepasseRecebido.data, RepasseRecebido.criado_em)
        )
    )
    for r in repasses:
        recebido[(r.data, r.origem)] += r.valor

    linhas = []
    por_origem: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"bruto": ZERO, "taxa": ZERO, "liquido": ZERO, "recebido": ZERO}
    )
    for dia, origem in sorted(set(previsto) | set(recebido)):
        prev = previsto.get((dia, origem), {"vendas": 0, "bruto": ZERO, "taxa": ZERO})
        taxa = arredondar(prev["taxa"])
        liquido = arredondar(prev["bruto"] - taxa)
        rec = arredondar(recebido.get((dia, origem), ZERO))
        diferenca = rec - liquido
        tot = por_origem[origem]
        tot["bruto"] += prev["bruto"]
        tot["taxa"] += taxa
        tot["liquido"] += liquido
        tot["recebido"] += rec
        linhas.append(
            {
                "data": dia.isoformat(),
                "origem": origem,
                "origem_nome": NOMES[origem],
                "vendas": prev["vendas"],
                "bruto": str(arredondar(prev["bruto"])),
                "taxa": str(taxa),
                "liquido_previsto": str(liquido),
                "recebido": str(rec),
                "diferenca": str(diferenca),
                # Tolerância de R$ 0,05 para arredondamento da adquirente.
                "confere": abs(diferenca) <= Decimal("0.05"),
            }
        )
    totais = []
    for origem in ORIGENS_REPASSE:
        if origem not in por_origem:
            continue
        t = por_origem[origem]
        totais.append(
            {
                "origem": origem,
                "origem_nome": NOMES[origem],
                "bruto": str(arredondar(t["bruto"])),
                "taxa": str(arredondar(t["taxa"])),
                "liquido_previsto": str(arredondar(t["liquido"])),
                "recebido": str(arredondar(t["recebido"])),
                "diferenca": str(arredondar(t["recebido"] - t["liquido"])),
            }
        )
    return {
        "de": p.de.isoformat(),
        "ate": p.ate.isoformat(),
        "linhas": linhas,
        "totais": totais,
        "divergencias": sum(1 for linha in linhas if not linha["confere"]),
        "repasses": [saida_repasse(r) for r in repasses],
    }


def saida_repasse(r: RepasseRecebido) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "data": r.data.isoformat(),
        "origem": r.origem,
        "origem_nome": NOMES[r.origem],
        "valor": str(r.valor),
        "descricao": r.descricao,
    }


# --- Importar CSV do extrato -------------------------------------------------------------

_APELIDOS = {
    "credito": "credito",
    "crédito": "credito",
    "debito": "debito",
    "débito": "debito",
    "voucher": "voucher",
    "vale": "voucher",
    "cartao_online": "cartao_online",
    "cartão online": "cartao_online",
    "cartao online": "cartao_online",
    "ifood": "ifood",
    "app_delivery": "app_delivery",
    "apps": "app_delivery",
    "outros apps": "app_delivery",
    "rappi": "app_delivery",
    "99food": "app_delivery",
    "aiqfome": "app_delivery",
}


def _data(v: str) -> date:
    v = v.strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError(v)


def _valor(v: str) -> Decimal:
    v = re.sub(r"[R$\s]", "", v.strip())
    if "," in v:
        v = v.replace(".", "").replace(",", ".")
    return Decimal(v)


def ler_csv(texto: str, origem_padrao: str | None) -> list[tuple[date, str, Decimal, str | None]]:
    """Colunas: data; valor; origem (opcional); descrição (opcional). Aceita
    `;` ou `,`, data dd/mm/aaaa ou aaaa-mm-dd e valor 1.234,56 ou 1234.56. A
    primeira linha pode ser o cabeçalho."""
    linhas = [linha for linha in texto.splitlines() if linha.strip()]
    if not linhas:
        raise ErroApi("csv_vazio", "O arquivo está vazio.", 422)
    if len(linhas) > 5000:
        raise ErroApi("csv_grande", "Envie até 5.000 linhas por vez.", 422)
    sep = ";" if linhas[0].count(";") >= linhas[0].count(",") else ","
    saida: list[tuple[date, str, Decimal, str | None]] = []
    erros = []
    for n, partes in enumerate(csv.reader(io.StringIO("\n".join(linhas)), delimiter=sep), 1):
        partes = [p.strip() for p in partes]
        if n == 1 and partes and partes[0].lower().startswith("data"):
            continue
        try:
            dia = _data(partes[0])
            valor = arredondar(_valor(partes[1]))
            bruto = (partes[2] if len(partes) > 2 else "").strip().lower()
            origem = _APELIDOS.get(bruto) if bruto else origem_padrao
            if origem is None:
                raise ValueError("origem")
            descricao = (partes[3] if len(partes) > 3 else "")[:120] or None
        except (IndexError, ValueError, InvalidOperation):
            erros.append(n)
            continue
        saida.append((dia, origem, valor, descricao))
    if erros:
        raise ErroApi(
            "csv_invalido",
            "Algumas linhas não puderam ser lidas. Confira data, valor e forma.",
            422,
            {"linhas": erros[:20]},
        )
    return saida


async def lancar(
    db: AsyncSession,
    loja_id: uuid.UUID,
    itens: list[tuple[date, str, Decimal, str | None]],
    usuario_id: uuid.UUID,
) -> list[RepasseRecebido]:
    novos = [
        RepasseRecebido(
            loja_id=loja_id,
            data=dia,
            origem=origem,
            valor=valor,
            descricao=descricao,
            criado_por=usuario_id,
        )
        for dia, origem, valor, descricao in itens
    ]
    db.add_all(novos)
    await db.flush()
    return novos
