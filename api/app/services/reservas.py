"""Reserva de mesa pelo link da loja.

O cliente pede dia, hora e número de pessoas em `/r/<slug>`. A equipe vê as
reservas do dia, confirma, escolhe a mesa e marca a chegada. Perto do horário,
a mesa escolhida aparece como "reservada" para o atendente.

Config da loja (`loja.config["reservas"]`):
- `ativo`: recebe reservas pelo link;
- `confirmacao`: `manual` (a equipe confirma) ou `automatica`;
- `antecedencia_min`: minutos mínimos entre o pedido e o horário;
- `dias_max`: até quantos dias à frente;
- `max_pessoas`: maior grupo aceito pelo link;
- `duracao_min`: quanto tempo a mesa fica segura;
- `aviso_min`: quantos minutos antes a mesa aparece reservada;
- `tolerancia_min`: atraso aceito antes de a reserva poder ser dada como "não veio".
"""

import secrets
import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, PontoAtendimento, Reserva
from app.services.cardapio import dentro_do_horario
from app.services.eventos import publicar, registrar
from app.services.fidelidade import mascarar, normalizar_telefone
from app.services.sessao import config_da_loja

PADRAO: dict[str, Any] = {
    "ativo": False,
    "confirmacao": "manual",
    "antecedencia_min": 60,
    "dias_max": 30,
    "max_pessoas": 12,
    "duracao_min": 120,
    "aviso_min": 60,
    "tolerancia_min": 20,
}
ATIVAS = ("pendente", "confirmada")
# De onde para onde a reserva pode ir.
TRANSICOES: dict[str, tuple[str, ...]] = {
    "pendente": ("confirmada", "cancelada", "chegou"),
    "confirmada": ("chegou", "cancelada", "nao_veio", "pendente"),
    "chegou": (),
    "cancelada": (),
    "nao_veio": ("confirmada",),
}
# Um mesmo celular não segura mais que isto de reservas futuras pelo link.
MAX_ATIVAS_POR_TELEFONE = 3


def config_reservas(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("reservas") or {})}


def publico(loja: Loja) -> dict[str, Any]:
    c = config_reservas(loja)
    return {
        "ativo": bool(c["ativo"]),
        "nome": loja.nome,
        "logo_url": loja.logo_url,
        "cor_primaria": loja.cor_primaria,
        "max_pessoas": c["max_pessoas"],
        "dias_max": c["dias_max"],
        "antecedencia_min": c["antecedencia_min"],
        "confirmacao": c["confirmacao"],
        "horario_funcionamento": config_da_loja(loja).get("horario_funcionamento") or None,
        "fuso": loja.fuso,
    }


def saida(r: Reserva, ponto: PontoAtendimento | None = None, *, completo: bool = True) -> dict:
    """`completo=False` (cliente pelo link): celular mascarado, sem dados internos."""
    base = {
        "id": str(r.id),
        "nome": r.nome,
        "telefone": r.telefone if completo else mascarar(r.telefone),
        "pessoas": r.pessoas,
        "inicio": r.inicio.isoformat(),
        "duracao_min": r.duracao_min,
        "observacao": r.observacao,
        "status": r.status,
    }
    if completo:
        base.update(
            origem=r.origem,
            ponto_id=str(r.ponto_id) if r.ponto_id else None,
            mesa=ponto.identificador if ponto else None,
            criado_em=r.criado_em.isoformat() if r.criado_em else None,
        )
    else:
        base["mesa"] = ponto.identificador if ponto else None
    return base


def _fim(r: Reserva) -> datetime:
    return r.inicio + timedelta(minutes=r.duracao_min)


async def _mesa(db: AsyncSession, loja_id: uuid.UUID, ponto_id: uuid.UUID) -> PontoAtendimento:
    ponto = await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.loja_id == loja_id, PontoAtendimento.id == ponto_id
        )
    )
    if ponto is None or ponto.tipo != "mesa" or not ponto.ativo:
        raise ErroApi("mesa_invalida", "Escolha uma mesa ativa da loja.", 422)
    return ponto


async def _conflito(
    db: AsyncSession,
    loja_id: uuid.UUID,
    ponto_id: uuid.UUID,
    inicio: datetime,
    fim: datetime,
    ignorar: uuid.UUID | None = None,
) -> Reserva | None:
    """Outra reserva ativa da mesma mesa que se sobrepõe ao horário."""
    filtros = [
        Reserva.loja_id == loja_id,
        Reserva.ponto_id == ponto_id,
        Reserva.status.in_(ATIVAS),
        Reserva.inicio < fim,
        Reserva.inicio + func.make_interval(0, 0, 0, 0, 0, Reserva.duracao_min) > inicio,
    ]
    if ignorar is not None:
        filtros.append(Reserva.id != ignorar)
    return await db.scalar(select(Reserva).where(*filtros).limit(1))


async def _travar_mesa(db: AsyncSession, ponto_id: uuid.UUID) -> None:
    # Duas reservas para a mesma mesa ao mesmo tempo: uma espera a outra.
    await db.execute(
        select(PontoAtendimento.id).where(PontoAtendimento.id == ponto_id).with_for_update()
    )


async def criar(
    db: AsyncSession,
    loja: Loja,
    *,
    nome: str,
    telefone: str,
    pessoas: int,
    inicio: datetime,
    observacao: str | None = None,
    origem: str = "link",
    ponto_id: uuid.UUID | None = None,
    duracao_min: int | None = None,
    usuario_id: uuid.UUID | None = None,
    agora: datetime | None = None,
) -> Reserva:
    c = config_reservas(loja)
    agora = agora or datetime.now(UTC)
    if inicio.tzinfo is None:
        inicio = inicio.replace(tzinfo=ZoneInfo(loja.fuso))
    telefone = normalizar_telefone(telefone)
    nome = " ".join(nome.split())
    if len(nome) < 2:
        raise ErroApi("nome_invalido", "Informe o nome para a reserva.", 422)
    if origem == "link":
        if not c["ativo"]:
            raise ErroApi("reservas_desligadas", "Esta loja não recebe reservas pelo link.", 404)
        if pessoas > int(c["max_pessoas"]):
            raise ErroApi(
                "grupo_grande",
                f"Pelo link, a reserva vai até {c['max_pessoas']} pessoas. "
                "Para grupos maiores, fale com a loja.",
                422,
                {"max_pessoas": c["max_pessoas"]},
            )
        if inicio < agora + timedelta(minutes=int(c["antecedencia_min"])):
            raise ErroApi(
                "antecedencia",
                f"Reserve com pelo menos {c['antecedencia_min']} minutos de antecedência.",
                422,
            )
        if inicio > agora + timedelta(days=int(c["dias_max"])):
            raise ErroApi(
                "longe_demais", f"Dá para reservar até {c['dias_max']} dias à frente.", 422
            )
        horario = config_da_loja(loja).get("horario_funcionamento") or None
        if not dentro_do_horario(horario, inicio.astimezone(ZoneInfo(loja.fuso))):
            raise ErroApi("fora_do_horario", "A loja não está aberta nesse horário.", 422)
        ativas = await db.scalar(
            select(func.count())
            .select_from(Reserva)
            .where(
                Reserva.loja_id == loja.id,
                Reserva.telefone == telefone,
                Reserva.status.in_(ATIVAS),
                Reserva.inicio >= agora,
            )
        )
        if ativas >= MAX_ATIVAS_POR_TELEFONE:
            raise ErroApi(
                "reservas_demais",
                "Este celular já tem reservas marcadas. Cancele uma ou fale com a loja.",
                409,
            )
    elif inicio < agora - timedelta(hours=12):
        raise ErroApi("horario_passado", "Esse horário já passou.", 422)

    r = Reserva(
        loja_id=loja.id,
        nome=nome[:60],
        telefone=telefone,
        pessoas=pessoas,
        inicio=inicio,
        duracao_min=duracao_min or int(c["duracao_min"]),
        observacao=(observacao or "").strip()[:300] or None,
        origem=origem,
        status=(
            "confirmada" if origem == "equipe" or c["confirmacao"] == "automatica" else "pendente"
        ),
        token=secrets.token_urlsafe(24),
        criada_por=usuario_id,
    )
    if ponto_id is not None:
        await _definir_mesa(db, loja.id, r, ponto_id)
    db.add(r)
    await db.flush()
    registrar(
        db,
        loja.id,
        "reserva.criada",
        ref_tabela="reserva",
        ref_id=r.id,
        usuario_id=usuario_id,
        dados={"origem": origem, "pessoas": pessoas, "inicio": inicio.isoformat()},
    )
    return r


async def _definir_mesa(
    db: AsyncSession, loja_id: uuid.UUID, r: Reserva, ponto_id: uuid.UUID | None
) -> None:
    if ponto_id is None:
        r.ponto_id = None
        return
    await _mesa(db, loja_id, ponto_id)
    await _travar_mesa(db, ponto_id)
    outra = await _conflito(db, loja_id, ponto_id, r.inicio, _fim(r), ignorar=r.id)
    if outra is not None:
        hora = outra.inicio.strftime("%H:%M")
        raise ErroApi(
            "mesa_reservada",
            f"Essa mesa já tem a reserva de {outra.nome} nesse horário ({hora}).",
            409,
            {"reserva_id": str(outra.id)},
        )
    r.ponto_id = ponto_id


async def atualizar(
    db: AsyncSession,
    loja: Loja,
    r: Reserva,
    *,
    usuario_id: uuid.UUID | None,
    status: str | None = None,
    mudar_mesa: bool = False,
    ponto_id: uuid.UUID | None = None,
    inicio: datetime | None = None,
    pessoas: int | None = None,
    observacao: str | None = None,
) -> Reserva:
    anterior = r.status
    if status is not None and status != r.status:
        if status not in TRANSICOES.get(r.status, ()):
            raise ErroApi(
                "transicao_invalida",
                f"Não dá para passar a reserva de “{r.status}” para “{status}”.",
                409,
            )
        r.status = status
    if inicio is not None:
        r.inicio = inicio if inicio.tzinfo else inicio.replace(tzinfo=ZoneInfo(loja.fuso))
    if pessoas is not None:
        r.pessoas = pessoas
    if observacao is not None:
        r.observacao = observacao.strip()[:300] or None
    if mudar_mesa or (inicio is not None and r.ponto_id):
        await _definir_mesa(db, loja.id, r, ponto_id if mudar_mesa else r.ponto_id)
    r.atualizada_por = usuario_id
    await db.flush()
    registrar(
        db,
        loja.id,
        "reserva.atualizada",
        ref_tabela="reserva",
        ref_id=r.id,
        usuario_id=usuario_id,
        dados={"de": anterior, "para": r.status, "ponto_id": str(r.ponto_id or "")},
    )
    return r


async def avisar(loja_id: uuid.UUID, r: Reserva) -> None:
    await publicar(loja_id, "reserva.atualizada", reserva_id=r.id, status=r.status)


def dia_da_loja(loja: Loja, dia: date) -> tuple[datetime, datetime]:
    fuso = ZoneInfo(loja.fuso)
    ini = datetime.combine(dia, time.min, tzinfo=fuso)
    return ini, ini + timedelta(days=1)


async def do_dia(
    db: AsyncSession, loja: Loja, dia: date
) -> list[tuple[Reserva, PontoAtendimento | None]]:
    ini, fim = dia_da_loja(loja, dia)
    linhas = await db.execute(
        select(Reserva, PontoAtendimento)
        .outerjoin(
            PontoAtendimento,
            and_(
                PontoAtendimento.loja_id == Reserva.loja_id,
                PontoAtendimento.id == Reserva.ponto_id,
            ),
        )
        .where(Reserva.loja_id == loja.id, Reserva.inicio >= ini, Reserva.inicio < fim)
        .order_by(Reserva.inicio, Reserva.criado_em)
    )
    return [(r, p) for r, p in linhas.all()]


async def proximas_por_mesa(
    db: AsyncSession, loja: Loja, agora: datetime | None = None
) -> dict[uuid.UUID, Reserva]:
    """Reserva ativa de cada mesa que começa nos próximos `aviso_min` minutos
    (ou começou há pouco, dentro da tolerância)."""
    c = config_reservas(loja)
    agora = agora or datetime.now(UTC)
    linhas = await db.scalars(
        select(Reserva)
        .where(
            Reserva.loja_id == loja.id,
            Reserva.ponto_id.is_not(None),
            Reserva.status.in_(ATIVAS),
            Reserva.inicio <= agora + timedelta(minutes=int(c["aviso_min"])),
            Reserva.inicio >= agora - timedelta(minutes=int(c["tolerancia_min"])),
        )
        .order_by(Reserva.inicio)
    )
    saida_: dict[uuid.UUID, Reserva] = {}
    for r in linhas:
        saida_.setdefault(r.ponto_id, r)
    return saida_


async def por_token(db: AsyncSession, token: str) -> tuple[Reserva, Loja]:
    if not 16 <= len(token) <= 64:
        raise ErroApi("nao_encontrado", "Reserva não encontrada.", 404)
    linha = (
        await db.execute(
            select(Reserva, Loja)
            .join(Loja, Loja.id == Reserva.loja_id)
            .where(Reserva.token == token)
        )
    ).first()
    if linha is None:
        raise ErroApi("nao_encontrado", "Reserva não encontrada.", 404)
    return linha[0], linha[1]
