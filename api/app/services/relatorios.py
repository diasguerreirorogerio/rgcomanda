"""Relatórios da loja (seção 7.5). Período em datas no fuso da loja; vendas
contam só itens não cancelados de pedidos não cancelados."""

import csv
import io
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, exists, extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import (
    CaixaTurno,
    Categoria,
    Chamado,
    Entrega,
    Entregador,
    Evento,
    Pagamento,
    Pedido,
    PedidoItem,
    PontoAtendimento,
    Produto,
    Sessao,
    Usuario,
)
from app.models.atendimento import PREPARAR_EM
from app.schemas.comum import arredondar

MAX_DIAS = 366
ORIGENS = {
    "qr": "QR Code",
    "atendente": "Atendente",
    "balcao": "Balcão",
    "online": "Pedido online",
    "ifood": "iFood",
    "rappi": "Rappi",
    "99food": "99Food",
    "aiqfome": "aiqfome",
}


@dataclass(frozen=True)
class Periodo:
    de: date
    ate: date  # inclusivo
    fuso: str

    @property
    def inicio(self) -> datetime:
        return datetime.combine(self.de, time.min, ZoneInfo(self.fuso)).astimezone(UTC)

    @property
    def fim(self) -> datetime:
        return datetime.combine(
            self.ate + timedelta(days=1), time.min, ZoneInfo(self.fuso)
        ).astimezone(UTC)

    @property
    def anterior(self) -> "Periodo":
        """O período de mesma duração que termina na véspera deste."""
        dias = (self.ate - self.de).days + 1
        return Periodo(self.de - timedelta(days=dias), self.de - timedelta(days=1), self.fuso)


def periodo(de: date | None, ate: date | None, fuso: str) -> Periodo:
    hoje = datetime.now(ZoneInfo(fuso)).date()
    ate = ate or hoje
    de = de or ate - timedelta(days=29)
    if de > ate:
        raise ErroApi("periodo_invalido", "A data inicial deve vir antes da final.", 422)
    if (ate - de).days >= MAX_DIAS:
        raise ErroApi("periodo_invalido", "O período máximo é de um ano.", 422)
    return Periodo(de, ate, fuso)


def _dinheiro(v: Any) -> str:
    return str(arredondar(Decimal(v or 0)))


def _local(col: Any, fuso: str) -> Any:
    return func.timezone(fuso, col)


def _vendas_base(loja_id: uuid.UUID, p: Periodo) -> list[Any]:
    return [
        Pedido.loja_id == loja_id,
        Pedido.status != "cancelado",
        Pedido.criado_em >= p.inicio,
        Pedido.criado_em < p.fim,
    ]


def _item_vendido() -> Any:
    return and_(PedidoItem.pedido_id == Pedido.id, PedidoItem.status == "normal")


async def vendas_por_dia(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    dia = func.date(_local(Pedido.criado_em, p.fuso)).label("dia")
    linhas = await db.execute(
        select(
            dia, func.count(func.distinct(Pedido.id)), func.coalesce(func.sum(PedidoItem.total), 0)
        )
        .join(PedidoItem, _item_vendido())
        .where(*_vendas_base(loja_id, p))
        .group_by(dia)
        .order_by(dia)
    )
    por_dia = {d: (n, t) for d, n, t in linhas}
    saida, d = [], p.de
    while d <= p.ate:  # dias sem venda aparecem zerados
        n, t = por_dia.get(d, (0, 0))
        saida.append({"dia": d.isoformat(), "pedidos": n, "total": _dinheiro(t)})
        d += timedelta(days=1)
    return saida


async def vendas_por_hora(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    hora = extract("hour", _local(Pedido.criado_em, p.fuso)).label("hora")
    linhas = await db.execute(
        select(
            hora, func.count(func.distinct(Pedido.id)), func.coalesce(func.sum(PedidoItem.total), 0)
        )
        .join(PedidoItem, _item_vendido())
        .where(*_vendas_base(loja_id, p))
        .group_by(hora)
    )
    por_hora = {int(h): (n, t) for h, n, t in linhas}
    return [
        {
            "hora": h,
            "pedidos": por_hora.get(h, (0, 0))[0],
            "total": _dinheiro(por_hora.get(h, (0, 0))[1]),
        }
        for h in range(24)
    ]


DIAS_SEMANA = ("Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo")


async def movimento(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """Pedidos por dia da semana (1 = segunda) e hora. `media` divide pelas vezes
    que aquele dia da semana caiu no período, para comparar dias entre si."""
    quando = _local(Pedido.criado_em, p.fuso)
    dia, hora = extract("isodow", quando).label("dia"), extract("hour", quando).label("hora")
    linhas = await db.execute(
        select(
            dia,
            hora,
            func.count(func.distinct(Pedido.id)),
            func.coalesce(func.sum(PedidoItem.total), 0),
        )
        .join(PedidoItem, _item_vendido())
        .where(*_vendas_base(loja_id, p))
        .group_by(dia, hora)
        .order_by(dia, hora)
    )
    vezes: dict[int, int] = {}
    for n in range((p.ate - p.de).days + 1):
        d = (p.de + timedelta(days=n)).isoweekday()
        vezes[d] = vezes.get(d, 0) + 1
    return [
        {
            "dia_semana": int(d),
            "dia": DIAS_SEMANA[int(d) - 1],
            "hora": int(h),
            "pedidos": n,
            "media": str((Decimal(n) / vezes[int(d)]).quantize(Decimal("0.1"), ROUND_HALF_UP)),
            "total": _dinheiro(t),
        }
        for d, h, n, t in linhas
    ]


async def produtos(
    db: AsyncSession, loja_id: uuid.UUID, p: Periodo, limite: int = 50
) -> list[dict]:
    total = func.sum(PedidoItem.total).label("total")
    linhas = await db.execute(
        select(PedidoItem.nome_snapshot, func.sum(PedidoItem.quantidade), total, func.count())
        .join(Pedido, _item_vendido())
        .where(*_vendas_base(loja_id, p))
        .group_by(PedidoItem.nome_snapshot)
        .order_by(total.desc())
        .limit(limite)
    )
    return [
        {
            "produto": nome,
            "quantidade": str(Decimal(q).normalize() if q % 1 else int(q)),
            "total": _dinheiro(t),
            "vezes": n,
        }
        for nome, q, t, n in linhas
    ]


async def por_origem(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    linhas = await db.execute(
        select(
            Pedido.origem,
            func.count(func.distinct(Pedido.id)),
            func.coalesce(func.sum(PedidoItem.total), 0),
        )
        .join(PedidoItem, _item_vendido())
        .where(*_vendas_base(loja_id, p))
        .group_by(Pedido.origem)
    )
    dados = {o: (n, t) for o, n, t in linhas}
    return [
        {
            "origem": o,
            "nome": nome,
            "pedidos": dados.get(o, (0, 0))[0],
            "total": _dinheiro(dados.get(o, (0, 0))[1]),
        }
        for o, nome in ORIGENS.items()
        # Os apps de delivery só aparecem quando tiveram pedido no período.
        if o in ("qr", "atendente", "balcao", "online") or o in dados
    ]


async def por_pagamento(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    from app.services.caixa import NOME_METODO

    linhas = await db.execute(
        select(Pagamento.metodo, func.count(), func.sum(Pagamento.valor))
        .where(
            Pagamento.loja_id == loja_id,
            Pagamento.status == "pago",
            Pagamento.pago_em >= p.inicio,
            Pagamento.pago_em < p.fim,
        )
        .group_by(Pagamento.metodo)
        .order_by(func.sum(Pagamento.valor).desc())
    )
    return [
        {"metodo": m, "nome": NOME_METODO.get(m, m), "quantidade": n, "total": _dinheiro(t)}
        for m, n, t in linhas
    ]


async def cancelamentos(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    linhas = await db.execute(
        select(
            PedidoItem.atualizado_em,
            Pedido.numero,
            PedidoItem.nome_snapshot,
            PedidoItem.quantidade,
            PedidoItem.total,
            PedidoItem.motivo_cancelamento,
            Usuario.nome,
        )
        .join(Pedido, PedidoItem.pedido_id == Pedido.id)
        .outerjoin(Usuario, Usuario.id == PedidoItem.cancelado_por)
        .where(
            PedidoItem.loja_id == loja_id,
            PedidoItem.status == "cancelado",
            PedidoItem.atualizado_em >= p.inicio,
            PedidoItem.atualizado_em < p.fim,
        )
        .order_by(PedidoItem.atualizado_em.desc())
        .limit(500)
    )
    fuso = ZoneInfo(p.fuso)
    return [
        {
            "quando": quando.astimezone(fuso).isoformat(timespec="minutes"),
            "pedido": numero,
            "item": nome,
            "quantidade": str(q.normalize()),
            "valor": _dinheiro(t),
            "motivo": motivo or "",
            "por": quem or "",
        }
        for quando, numero, nome, q, t, motivo, quem in linhas
    ]


async def cortesias(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """O que saiu de graça no período, pelo valor que seria cobrado."""
    linhas = await db.execute(
        select(
            PedidoItem.cortesia_em,
            Pedido.numero,
            PedidoItem.nome_snapshot,
            PedidoItem.quantidade,
            PedidoItem.cortesia_valor,
            PedidoItem.cortesia_motivo,
            Usuario.nome,
        )
        .join(Pedido, PedidoItem.pedido_id == Pedido.id)
        .outerjoin(Usuario, Usuario.id == PedidoItem.cortesia_por)
        .where(
            PedidoItem.loja_id == loja_id,
            PedidoItem.status == "normal",
            PedidoItem.cortesia_em >= p.inicio,
            PedidoItem.cortesia_em < p.fim,
        )
        .order_by(PedidoItem.cortesia_em.desc())
        .limit(500)
    )
    fuso = ZoneInfo(p.fuso)
    return [
        {
            "quando": quando.astimezone(fuso).isoformat(timespec="minutes"),
            "pedido": numero,
            "item": nome,
            "quantidade": str(q.normalize()),
            "valor": _dinheiro(v),
            "motivo": motivo or "",
            "por": quem or "",
        }
        for quando, numero, nome, q, v, motivo, quem in linhas
    ]


async def caixas(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """Caixas fechados no período, com a diferença do dinheiro contado."""
    linhas = await db.execute(
        select(CaixaTurno, Usuario.nome)
        .outerjoin(Usuario, Usuario.id == CaixaTurno.aberto_por)
        .where(
            CaixaTurno.loja_id == loja_id,
            CaixaTurno.status == "fechado",
            CaixaTurno.fechado_em >= p.inicio,
            CaixaTurno.fechado_em < p.fim,
        )
        .order_by(CaixaTurno.fechado_em.desc())
        .limit(500)
    )
    fuso = ZoneInfo(p.fuso)
    return [
        {
            "abertura": t.aberto_em.astimezone(fuso).isoformat(timespec="minutes"),
            "fechamento": t.fechado_em.astimezone(fuso).isoformat(timespec="minutes"),
            "operador": nome or "",
            "recebido": _dinheiro((t.resumo or {}).get("total_recebido")),
            "esperado": _dinheiro((t.resumo or {}).get("dinheiro_esperado")),
            "contado": _dinheiro(t.valor_contado),
            "diferenca": _dinheiro(t.diferenca),
        }
        for t, nome in linhas
    ]


async def preparo(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """Tempo médio dos pedidos em que cada produto saiu, do mais demorado ao mais
    rápido. O tempo é o do pedido inteiro: a cozinha não marca item por item."""
    segundos = extract(
        "epoch", Pedido.pronto_em - func.coalesce(Pedido.confirmado_em, Pedido.criado_em)
    )
    # Um pedido com o mesmo produto em duas linhas conta uma vez só.
    por_pedido = (
        select(
            PedidoItem.nome_snapshot.label("produto"),
            Pedido.id,
            func.max(segundos).label("segundos"),
        )
        .join(PedidoItem, _item_vendido())
        .where(
            *_vendas_base(loja_id, p),
            Pedido.pronto_em.is_not(None),
            Pedido.preparo_em.is_not(None),
            PedidoItem.setor_preparo != "nenhum",
            ~exists().where(Sessao.id == Pedido.sessao_id, PREPARAR_EM.is_not(None)),
        )
        .group_by(PedidoItem.nome_snapshot, Pedido.id)
        .subquery()
    )
    media = func.avg(por_pedido.c.segundos)
    linhas = await db.execute(
        select(por_pedido.c.produto, func.count(), media, func.max(por_pedido.c.segundos))
        .group_by(por_pedido.c.produto)
        .order_by(media.desc(), por_pedido.c.produto)
        .limit(50)
    )
    return [
        {
            "produto": nome,
            "pedidos": n,
            "tempo_medio_min": round(float(m) / 60),
            "maior_tempo_min": round(float(maior) / 60),
        }
        for nome, n, m, maior in linhas
    ]


async def mesas(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """Movimento de cada mesa nas contas fechadas do período."""
    total = func.sum(Sessao.total)
    linhas = await db.execute(
        select(
            PontoAtendimento.identificador,
            PontoAtendimento.ambiente,
            PontoAtendimento.lugares,
            func.count(),
            total,
            func.avg(extract("epoch", Sessao.fechada_em - Sessao.aberta_em)),
        )
        .join(
            PontoAtendimento,
            and_(
                PontoAtendimento.loja_id == Sessao.loja_id, PontoAtendimento.id == Sessao.ponto_id
            ),
        )
        .where(
            Sessao.loja_id == loja_id,
            Sessao.status == "fechada",
            Sessao.fechada_em >= p.inicio,
            Sessao.fechada_em < p.fim,
            PontoAtendimento.tipo == "mesa",
        )
        .group_by(PontoAtendimento.id)
        .order_by(total.desc(), PontoAtendimento.identificador)
    )
    return [
        {
            "mesa": nome,
            "ambiente": ambiente or "",
            "lugares": lugares or "",
            "contas": n,
            "total": _dinheiro(soma),
            "ticket_medio": _dinheiro(Decimal(soma) / n),
            "tempo_medio_min": round(float(tempo) / 60),
        }
        for nome, ambiente, lugares, n, soma, tempo in linhas
    ]


async def descontos(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """Descontos dados à mão nas contas fechadas no período (cupom e cashback
    ficam de fora). Motivo e autor são os da última mudança."""
    contas = (
        await db.execute(
            select(Sessao.id, Sessao.fechada_em, PontoAtendimento.identificador, Sessao.desconto)
            .join(
                PontoAtendimento,
                and_(
                    PontoAtendimento.loja_id == Sessao.loja_id,
                    PontoAtendimento.id == Sessao.ponto_id,
                ),
            )
            .where(
                Sessao.loja_id == loja_id,
                Sessao.status == "fechada",
                Sessao.desconto > 0,
                Sessao.fechada_em >= p.inicio,
                Sessao.fechada_em < p.fim,
            )
            .order_by(Sessao.fechada_em.desc())
            .limit(500)
        )
    ).all()
    ultimos: dict[uuid.UUID, tuple[str, str]] = {}
    if contas:
        for ref, dados, nome in await db.execute(
            select(Evento.ref_id, Evento.dados, Usuario.nome)
            .outerjoin(Usuario, Usuario.id == Evento.usuario_id)
            .where(
                Evento.loja_id == loja_id,
                Evento.tipo == "sessao.desconto",
                Evento.ref_id.in_([c[0] for c in contas]),
            )
            .order_by(Evento.criado_em)
        ):
            ultimos[ref] = (dados.get("motivo") or "", nome or "")
    fuso = ZoneInfo(p.fuso)
    return [
        {
            "quando": quando.astimezone(fuso).isoformat(timespec="minutes"),
            "conta": ponto,
            "valor": _dinheiro(valor),
            "motivo": ultimos.get(sid, ("", ""))[0],
            "por": ultimos.get(sid, ("", ""))[1],
        }
        for sid, quando, ponto, valor in contas
    ]


async def curva_abc(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """Curva ABC pelo faturamento: A são os produtos que somam os primeiros 80%
    das vendas, B os 15% seguintes e C o resto. Produto do cardápio sem nenhuma
    venda no período aparece no fim, como C."""
    vendas = {
        pid: (Decimal(q), Decimal(t))
        for pid, q, t in await db.execute(
            select(
                PedidoItem.produto_id, func.sum(PedidoItem.quantidade), func.sum(PedidoItem.total)
            )
            .join(Pedido, _item_vendido())
            .where(*_vendas_base(loja_id, p), PedidoItem.produto_id.is_not(None))
            .group_by(PedidoItem.produto_id)
        )
    }
    produtos_loja = await db.execute(
        select(Produto.id, Produto.nome, Categoria.nome)
        .join(
            Categoria,
            and_(Categoria.loja_id == Produto.loja_id, Categoria.id == Produto.categoria_id),
        )
        .where(Produto.loja_id == loja_id)
    )
    zero = (Decimal("0"), Decimal("0"))
    linhas = sorted(
        ((nome, cat, *vendas.get(i, zero)) for i, nome, cat in produtos_loja),
        key=lambda x: (-x[3], x[0]),
    )
    total = sum((x[3] for x in linhas), Decimal("0"))
    saida, antes = [], Decimal("0")
    for nome, cat, q, t in linhas:
        # Pelo acumulado ANTES do produto: o que cruza os 80% ainda é A.
        classe = "C"
        if t > 0:
            classe = "A" if antes < total * 80 / 100 else "B" if antes < total * 95 / 100 else "C"
        antes += t
        saida.append(
            {
                "classe": classe,
                "produto": nome,
                "categoria": cat,
                "quantidade": f"{q.normalize():f}",
                "total": _dinheiro(t),
                "participacao_pct": str((t * 100 / total).quantize(Decimal("0.1")))
                if total
                else "0.0",
            }
        )
    return saida


async def resumo(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> dict:
    vendas = (
        await db.execute(
            select(
                func.count(func.distinct(Pedido.id)), func.coalesce(func.sum(PedidoItem.total), 0)
            )
            .join(PedidoItem, _item_vendido())
            .where(*_vendas_base(loja_id, p))
        )
    ).one()
    contas = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(Sessao.total), 0)).where(
                Sessao.loja_id == loja_id,
                Sessao.status == "fechada",
                Sessao.fechada_em >= p.inicio,
                Sessao.fechada_em < p.fim,
            )
        )
    ).one()
    # Preparo: do pedido ir para a cozinha até ficar pronto (só o que foi preparado).
    inicio_preparo = func.coalesce(Pedido.confirmado_em, Pedido.criado_em)
    preparo = await db.scalar(
        select(func.avg(extract("epoch", Pedido.pronto_em - inicio_preparo))).where(
            *_vendas_base(loja_id, p),
            Pedido.pronto_em.is_not(None),
            Pedido.preparo_em.is_not(None),
            # Agendado espera de propósito: não conta como demora da cozinha.
            ~exists().where(Sessao.id == Pedido.sessao_id, PREPARAR_EM.is_not(None)),
        )
    )
    cancelados = (
        await db.execute(
            select(func.count(), func.coalesce(func.sum(PedidoItem.total), 0)).where(
                PedidoItem.loja_id == loja_id,
                PedidoItem.status == "cancelado",
                PedidoItem.atualizado_em >= p.inicio,
                PedidoItem.atualizado_em < p.fim,
            )
        )
    ).one()
    # Da abertura ao fechamento da conta, só mesas (balcão e online não ocupam lugar).
    permanencia = await db.scalar(
        select(func.avg(extract("epoch", Sessao.fechada_em - Sessao.aberta_em)))
        .join(
            PontoAtendimento,
            and_(
                PontoAtendimento.loja_id == Sessao.loja_id, PontoAtendimento.id == Sessao.ponto_id
            ),
        )
        .where(
            Sessao.loja_id == loja_id,
            Sessao.status == "fechada",
            Sessao.fechada_em >= p.inicio,
            Sessao.fechada_em < p.fim,
            PontoAtendimento.tipo == "mesa",
        )
    )
    # Do toque em "chamar garçom" até alguém marcar como atendido.
    chamados = await db.scalar(
        select(func.avg(extract("epoch", Chamado.atendido_em - Chamado.criado_em))).where(
            Chamado.loja_id == loja_id,
            Chamado.tipo == "garcom",
            Chamado.atendido_por.is_not(None),
            Chamado.criado_em >= p.inicio,
            Chamado.criado_em < p.fim,
        )
    )
    n_contas, soma_contas = contas
    return {
        "de": p.de.isoformat(),
        "ate": p.ate.isoformat(),
        "pedidos": vendas[0],
        "vendas": _dinheiro(vendas[1]),
        "contas_fechadas": n_contas,
        "total_contas": _dinheiro(soma_contas),
        "ticket_medio": _dinheiro(Decimal(soma_contas) / n_contas if n_contas else 0),
        "tempo_medio_preparo_min": round(float(preparo) / 60, 1) if preparo is not None else None,
        "tempo_medio_mesa_min": round(float(permanencia) / 60) if permanencia is not None else None,
        "tempo_medio_chamado_min": round(float(chamados) / 60, 1) if chamados is not None else None,
        "itens_cancelados": cancelados[0],
        "valor_cancelado": _dinheiro(cancelados[1]),
    }


async def garcons(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """Gorjeta por garçom: a taxa de serviço das contas fechadas no período vai
    para o garçom que atendeu a mesa. Contas sem garçom aparecem à parte."""
    linhas = await db.execute(
        select(
            Sessao.garcom_id,
            Usuario.nome,
            func.count(),
            func.coalesce(func.sum(Sessao.subtotal), 0),
            func.coalesce(func.sum(Sessao.taxa_servico), 0),
        )
        .outerjoin(Usuario, Usuario.id == Sessao.garcom_id)
        .where(
            Sessao.loja_id == loja_id,
            Sessao.status == "fechada",
            Sessao.fechada_em >= p.inicio,
            Sessao.fechada_em < p.fim,
        )
        .group_by(Sessao.garcom_id, Usuario.nome)
        .order_by(func.sum(Sessao.taxa_servico).desc())
    )
    return [
        {
            "garcom_id": str(g) if g else None,
            "garcom": nome if g else "Sem garçom",
            "contas": n,
            "consumo": _dinheiro(sub),
            "taxa_servico": _dinheiro(taxa),
        }
        for g, nome, n, sub, taxa in linhas
    ]


async def comissoes(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """Comissão por garçom: percentual (o do garçom ou, sem ele, o da loja) sobre o
    consumo das contas fechadas no período (itens menos desconto, sem a taxa de
    serviço, que já vai inteira para o garçom). Usa o percentual de hoje para o
    período todo."""
    from app.models import Loja

    loja = await db.get(Loja, loja_id)
    padrao = Decimal(str(((loja.config or {}) if loja else {}).get("comissao_pct") or "0"))
    consumo = func.greatest(Sessao.subtotal - Sessao.desconto, 0)
    linhas = await db.execute(
        select(
            Sessao.garcom_id,
            Usuario.nome,
            Usuario.comissao_percentual,
            func.count(),
            func.coalesce(func.sum(consumo), 0),
        )
        .join(Usuario, Usuario.id == Sessao.garcom_id)
        .where(
            Sessao.loja_id == loja_id,
            Sessao.status == "fechada",
            Sessao.fechada_em >= p.inicio,
            Sessao.fechada_em < p.fim,
        )
        .group_by(Sessao.garcom_id, Usuario.nome, Usuario.comissao_percentual)
        .order_by(Usuario.nome)
    )
    saida = []
    for g, nome, pct_proprio, n, base in linhas:
        pct = Decimal(pct_proprio) if pct_proprio is not None else padrao
        valor = arredondar(Decimal(base) * pct / 100)
        saida.append(
            {
                "garcom_id": str(g),
                "garcom": nome,
                "contas": n,
                "consumo": _dinheiro(base),
                "percentual": str(pct.quantize(Decimal("0.01"))),
                "comissao": _dinheiro(valor),
            }
        )
    return saida


async def entregadores(db: AsyncSession, loja_id: uuid.UUID, p: Periodo) -> list[dict]:
    """Entregas concluídas no período, por entregador, e quanto falta acertar."""
    acertado = func.coalesce(func.sum(Entrega.taxa).filter(Entrega.acertada_em.is_not(None)), 0)
    linhas = await db.execute(
        select(Entregador.id, Entregador.nome, func.count(), func.sum(Entrega.taxa), acertado)
        .join(
            Entregador,
            and_(Entregador.loja_id == Entrega.loja_id, Entregador.id == Entrega.entregador_id),
        )
        .where(
            Entrega.loja_id == loja_id,
            Entrega.status == "entregue",
            Entrega.entregue_em >= p.inicio,
            Entrega.entregue_em < p.fim,
        )
        .group_by(Entregador.id, Entregador.nome)
        .order_by(Entregador.nome)
    )
    return [
        {
            "entregador_id": str(i),
            "entregador": nome,
            "entregas": n,
            "taxas": _dinheiro(total),
            "acertado": _dinheiro(ok),
            "a_acertar": _dinheiro(Decimal(total or 0) - Decimal(ok or 0)),
        }
        for i, nome, n, total, ok in linhas
    ]


RELATORIOS = {
    "dias": (vendas_por_dia, ["dia", "pedidos", "total"]),
    "horas": (vendas_por_hora, ["hora", "pedidos", "total"]),
    "movimento": (movimento, ["dia", "hora", "pedidos", "media", "total"]),
    "produtos": (produtos, ["produto", "quantidade", "total", "vezes"]),
    "origem": (por_origem, ["nome", "pedidos", "total"]),
    "pagamentos": (por_pagamento, ["nome", "quantidade", "total"]),
    "cancelamentos": (
        cancelamentos,
        ["quando", "pedido", "item", "quantidade", "valor", "motivo", "por"],
    ),
    "cortesias": (
        cortesias,
        ["quando", "pedido", "item", "quantidade", "valor", "motivo", "por"],
    ),
    "preparo": (preparo, ["produto", "pedidos", "tempo_medio_min", "maior_tempo_min"]),
    "mesas": (
        mesas,
        ["mesa", "ambiente", "lugares", "contas", "total", "ticket_medio", "tempo_medio_min"],
    ),
    "descontos": (descontos, ["quando", "conta", "valor", "motivo", "por"]),
    "caixas": (
        caixas,
        ["abertura", "fechamento", "operador", "recebido", "esperado", "contado", "diferenca"],
    ),
    "abc": (
        curva_abc,
        ["classe", "produto", "categoria", "quantidade", "total", "participacao_pct"],
    ),
    "garcons": (garcons, ["garcom", "contas", "consumo", "taxa_servico"]),
    "comissoes": (comissoes, ["garcom", "contas", "consumo", "percentual", "comissao"]),
    "entregadores": (
        entregadores,
        ["entregador", "entregas", "taxas", "acertado", "a_acertar"],
    ),
}


def para_csv(linhas: list[dict], colunas: list[str]) -> str:
    """CSV para Excel brasileiro: `;` como separador e vírgula decimal."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(colunas)
    for linha in linhas:
        w.writerow([_celula(linha.get(c)) for c in colunas])
    return "﻿" + buf.getvalue()  # BOM: Excel reconhece UTF-8


def _celula(v: Any) -> str:
    if v is None:
        return ""
    s = str(v)
    if isinstance(v, str) and s.replace(".", "", 1).replace("-", "", 1).isdigit() and "." in s:
        return s.replace(".", ",")
    if s[:1] in ("=", "+", "-", "@") and not s[1:2].isdigit():
        return "'" + s  # evita fórmula maliciosa no Excel
    return s
