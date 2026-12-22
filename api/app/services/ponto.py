"""Ponto dos funcionários: entrada e saída pelo próprio sistema.

Controle interno da loja (não é o REP-P certificado da Portaria 671/2021 do
MTE). Cada pessoa marca o próprio ponto logada; a marcação alterna entre
entrada e saída. O gerente ou dono corrige com ajuste (registro novo com
motivo) ou cancelando uma marcação errada, com motivo. Nada é apagado.
"""

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, PontoRegistro, Usuario
from app.services.eventos import registrar
from app.services.relatorios import Periodo

# Duas marcações em menos de 1 minuto: provável toque duplo.
INTERVALO_MINIMO = timedelta(minutes=1)
# Entrada sem saída há mais que isso não conta horas (esqueceu de bater).
TURNO_MAXIMO = timedelta(hours=16)


def saida(r: PontoRegistro, fuso: str, nome: str | None = None) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "usuario_id": str(r.usuario_id),
        "usuario": nome,
        "tipo": r.tipo,
        "registrado_em": r.registrado_em.isoformat(),
        "hora_local": r.registrado_em.astimezone(ZoneInfo(fuso)).strftime("%d/%m %H:%M"),
        "origem": r.origem,
        "motivo": r.motivo,
        "cancelado": r.cancelado_em is not None,
        "motivo_cancelamento": r.motivo_cancelamento,
    }


async def _ultimo(
    db: AsyncSession, loja_id: uuid.UUID, usuario_id: uuid.UUID, antes: datetime | None = None
) -> PontoRegistro | None:
    q = select(PontoRegistro).where(
        PontoRegistro.loja_id == loja_id,
        PontoRegistro.usuario_id == usuario_id,
        PontoRegistro.cancelado_em.is_(None),
    )
    if antes is not None:
        q = q.where(PontoRegistro.registrado_em <= antes)
    return await db.scalar(q.order_by(PontoRegistro.registrado_em.desc()).limit(1))


def proximo_tipo(ultimo: PontoRegistro | None, agora: datetime) -> str:
    if ultimo is None or ultimo.tipo == "saida":
        return "entrada"
    # Entrada esquecida aberta de outro dia: a próxima marcação é entrada nova.
    return "saida" if agora - ultimo.registrado_em <= TURNO_MAXIMO else "entrada"


async def situacao(db: AsyncSession, loja: Loja, usuario_id: uuid.UUID) -> dict[str, Any]:
    agora = datetime.now(UTC)
    fuso = ZoneInfo(loja.fuso)
    inicio_dia = datetime.combine(agora.astimezone(fuso).date(), datetime.min.time(), fuso)
    hoje = list(
        await db.scalars(
            select(PontoRegistro)
            .where(
                PontoRegistro.loja_id == loja.id,
                PontoRegistro.usuario_id == usuario_id,
                PontoRegistro.registrado_em >= inicio_dia.astimezone(UTC),
            )
            .order_by(PontoRegistro.registrado_em)
        )
    )
    ultimo = await _ultimo(db, loja.id, usuario_id)
    return {
        "proximo": proximo_tipo(ultimo, agora),
        "trabalhando": proximo_tipo(ultimo, agora) == "saida",
        "hoje": [saida(r, loja.fuso) for r in hoje],
    }


async def marcar(
    db: AsyncSession, loja: Loja, usuario_id: uuid.UUID, tipo_esperado: str | None
) -> PontoRegistro:
    """Marca agora. `tipo_esperado` (o que a tela mostrava) evita marcar saída
    quando a pessoa achava que estava marcando entrada (outra aba, toque duplo)."""
    agora = datetime.now(UTC)
    ultimo = await _ultimo(db, loja.id, usuario_id)
    if ultimo is not None and agora - ultimo.registrado_em < INTERVALO_MINIMO:
        raise ErroApi("ponto_repetido", "Você acabou de marcar o ponto.", 409)
    tipo = proximo_tipo(ultimo, agora)
    if tipo_esperado and tipo_esperado != tipo:
        raise ErroApi(
            "ponto_mudou",
            f"O próximo registro é de {tipo}. Confira antes de marcar.",
            409,
            {"proximo": tipo},
        )
    r = PontoRegistro(
        loja_id=loja.id,
        usuario_id=usuario_id,
        tipo=tipo,
        registrado_em=agora,
        origem="app",
        criado_por=usuario_id,
    )
    db.add(r)
    await db.flush()
    registrar(
        db,
        loja.id,
        f"ponto.{tipo}",
        ref_tabela="ponto_registro",
        ref_id=r.id,
        usuario_id=usuario_id,
    )
    return r


async def ajustar(
    db: AsyncSession,
    loja: Loja,
    *,
    usuario_id: uuid.UUID,
    tipo: str,
    registrado_em: datetime,
    motivo: str,
    ator_id: uuid.UUID,
) -> PontoRegistro:
    """Marcação esquecida, lançada pelo gerente ou dono com motivo."""
    if registrado_em > datetime.now(UTC) + timedelta(minutes=5):
        raise ErroApi("horario_futuro", "O horário do ajuste não pode ser no futuro.", 422)
    u = await db.scalar(select(Usuario).where(Usuario.loja_id == loja.id, Usuario.id == usuario_id))
    if u is None:
        raise ErroApi("usuario_nao_encontrado", "Funcionário não encontrado.", 404)
    r = PontoRegistro(
        loja_id=loja.id,
        usuario_id=usuario_id,
        tipo=tipo,
        registrado_em=registrado_em,
        origem="ajuste",
        motivo=motivo,
        criado_por=ator_id,
    )
    db.add(r)
    await db.flush()
    registrar(
        db,
        loja.id,
        "ponto.ajuste",
        ref_tabela="ponto_registro",
        ref_id=r.id,
        usuario_id=ator_id,
        dados={"funcionario": u.nome, "tipo": tipo, "motivo": motivo},
    )
    return r


async def cancelar(
    db: AsyncSession, loja: Loja, registro_id: uuid.UUID, motivo: str, ator_id: uuid.UUID
) -> PontoRegistro:
    r = await db.scalar(
        select(PontoRegistro)
        .where(PontoRegistro.loja_id == loja.id, PontoRegistro.id == registro_id)
        .with_for_update()
    )
    if r is None:
        raise ErroApi("nao_encontrado", "Marcação não encontrada.", 404)
    if r.cancelado_em is not None:
        raise ErroApi("ja_cancelado", "Esta marcação já foi cancelada.", 409)
    r.cancelado_em = datetime.now(UTC)
    r.cancelado_por = ator_id
    r.motivo_cancelamento = motivo
    registrar(
        db,
        loja.id,
        "ponto.cancelado",
        ref_tabela="ponto_registro",
        ref_id=r.id,
        usuario_id=ator_id,
        dados={"motivo": motivo},
    )
    return r


def _horas(minutos: int) -> str:
    return f"{minutos // 60}:{minutos % 60:02d}"


async def relatorio(
    db: AsyncSession, loja: Loja, p: Periodo, usuario_id: uuid.UUID | None
) -> dict[str, Any]:
    """Por funcionário e dia: marcações, horas trabalhadas (pares entrada →
    saída) e pendências (entrada sem saída ou saída sem entrada)."""
    fuso = ZoneInfo(loja.fuso)
    q = (
        select(PontoRegistro, Usuario.nome)
        .join(Usuario, Usuario.id == PontoRegistro.usuario_id)
        .where(
            PontoRegistro.loja_id == loja.id,
            PontoRegistro.registrado_em >= p.inicio,
            PontoRegistro.registrado_em < p.fim + TURNO_MAXIMO,
        )
        .order_by(PontoRegistro.usuario_id, PontoRegistro.registrado_em)
    )
    if usuario_id:
        q = q.where(PontoRegistro.usuario_id == usuario_id)
    por_usuario: dict[uuid.UUID, list[PontoRegistro]] = defaultdict(list)
    nomes: dict[uuid.UUID, str] = {}
    todos: list[tuple[PontoRegistro, str]] = []
    for r, nome in await db.execute(q):
        nomes[r.usuario_id] = nome
        todos.append((r, nome))
        if r.cancelado_em is None:
            por_usuario[r.usuario_id].append(r)

    dias: dict[tuple[uuid.UUID, date], dict[str, Any]] = {}

    def _dia(uid: uuid.UUID, d: date) -> dict[str, Any]:
        return dias.setdefault((uid, d), {"minutos": 0, "pendencias": 0, "marcacoes": []})

    for uid, regs in por_usuario.items():
        aberta: PontoRegistro | None = None
        for r in regs:
            d = r.registrado_em.astimezone(fuso).date()
            if p.de <= d <= p.ate:
                _dia(uid, d)["marcacoes"].append(r.registrado_em.astimezone(fuso).strftime("%H:%M"))
            if r.tipo == "entrada":
                if aberta is not None:
                    da = aberta.registrado_em.astimezone(fuso).date()
                    if p.de <= da <= p.ate:
                        _dia(uid, da)["pendencias"] += 1
                aberta = r
            else:
                if aberta is None or r.registrado_em - aberta.registrado_em > TURNO_MAXIMO:
                    if p.de <= d <= p.ate:
                        _dia(uid, d)["pendencias"] += 1
                    if aberta is not None:
                        da = aberta.registrado_em.astimezone(fuso).date()
                        if p.de <= da <= p.ate:
                            _dia(uid, da)["pendencias"] += 1
                else:
                    # As horas contam no dia em que o turno começou.
                    da = aberta.registrado_em.astimezone(fuso).date()
                    if p.de <= da <= p.ate:
                        segundos = (r.registrado_em - aberta.registrado_em).total_seconds()
                        _dia(uid, da)["minutos"] += int(segundos // 60)
                aberta = None
        if aberta is not None:
            da = aberta.registrado_em.astimezone(fuso).date()
            if p.de <= da <= p.ate and datetime.now(UTC) - aberta.registrado_em > TURNO_MAXIMO:
                _dia(uid, da)["pendencias"] += 1

    funcionarios = []
    for uid in sorted(nomes, key=lambda u: nomes[u].lower()):
        linhas = [
            {
                "data": d.isoformat(),
                "marcacoes": v["marcacoes"],
                "horas": _horas(v["minutos"]),
                "minutos": v["minutos"],
                "pendencias": v["pendencias"],
            }
            for (u, d), v in sorted(dias.items(), key=lambda kv: kv[0][1])
            if u == uid
        ]
        if not linhas:
            continue
        total = sum(linha["minutos"] for linha in linhas)
        funcionarios.append(
            {
                "usuario_id": str(uid),
                "usuario": nomes[uid],
                "dias": linhas,
                "total_horas": _horas(total),
                "total_minutos": total,
                "pendencias": sum(linha["pendencias"] for linha in linhas),
            }
        )
    return {
        "de": p.de.isoformat(),
        "ate": p.ate.isoformat(),
        "funcionarios": funcionarios,
        "registros": [
            saida(r, loja.fuso, nome)
            for r, nome in todos
            if p.de <= r.registrado_em.astimezone(fuso).date() <= p.ate
        ],
    }
