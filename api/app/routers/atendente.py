"""Atendente (salão): mesas, lançamento de pedido, confirmação, cancelamento,
transferência e junção de mesas, chamados."""

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Chamado, Loja, Pedido, PedidoItem, PontoAtendimento, Sessao, Usuario
from app.models.atendimento import STATUS_SESSAO_ATIVA
from app.perfis import AREAS
from app.schemas.pedido import PedidoCriado, PedidoEntrada
from app.services import atendimento, limites, reservas
from app.services.cardapio import aplicar_horario, obter_estrutura, traduzir
from app.services.chamados import atender_chamado
from app.services.eventos import registrar
from app.services.online import resumo as resumo_entrega
from app.services.pedido import (
    avisar_pedido,
    criar_pedido,
    pedido_saida,
    sessao_saida,
    validar_idempotency_key,
)
from app.services.sessao import recalcular_sessao
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/atendente", tags=["atendente"])
salao = exigir_perfil(*AREAS["atendente"])
gerencia = exigir_perfil(*AREAS["admin"])


class ChamadoAtualizar(BaseModel):
    status: Literal["atendido"]


def _saida(c: Chamado, ponto: PontoAtendimento) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "tipo": c.tipo,
        "motivo": c.motivo,
        "status": c.status,
        "sessao_id": str(c.sessao_id),
        "ponto": {"tipo": ponto.tipo, "identificador": ponto.identificador},
        "criado_em": c.criado_em.isoformat(),
        "atendido_em": c.atendido_em.isoformat() if c.atendido_em else None,
    }


def _consulta(loja_id: uuid.UUID):  # type: ignore[no-untyped-def]
    return (
        select(Chamado, PontoAtendimento)
        .join(Sessao, and_(Sessao.loja_id == Chamado.loja_id, Sessao.id == Chamado.sessao_id))
        .join(
            PontoAtendimento,
            and_(
                PontoAtendimento.loja_id == Sessao.loja_id,
                PontoAtendimento.id == Sessao.ponto_id,
            ),
        )
        .where(Chamado.loja_id == loja_id)
    )


@router.get("/chamados")
async def listar_chamados(
    ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    """Chamados em aberto, mais antigos primeiro."""
    linhas = await db.execute(
        _consulta(ator.loja_id).where(Chamado.status == "aberto").order_by(Chamado.criado_em)
    )
    return [_saida(c, p) for c, p in linhas.all()]


@router.patch("/chamados/{chamado_id}")
async def atualizar_chamado(
    chamado_id: uuid.UUID,
    entrada: ChamadoAtualizar,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    linha = (await db.execute(_consulta(ator.loja_id).where(Chamado.id == chamado_id))).first()
    if linha is None:
        raise ErroApi("nao_encontrado", "Chamado não encontrado.", 404)
    chamado, ponto = linha
    await atender_chamado(db, chamado=chamado, usuario_id=ator.usuario_id)
    return _saida(chamado, ponto)


# --- Pedidos que pedem ação do salão ---------------------------------------------------


@router.get("/pedidos")
async def pedidos_pendentes(
    ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    """Pedidos aguardando confirmação e prontos para entregar, das contas abertas,
    mais antigos primeiro. Inclui itens sem preparo (ex.: bebidas), que o painel
    da cozinha não mostra."""
    linhas = (
        await db.execute(
            select(Pedido, Sessao, PontoAtendimento)
            .join(Sessao, and_(Sessao.loja_id == Pedido.loja_id, Sessao.id == Pedido.sessao_id))
            .join(
                PontoAtendimento,
                and_(
                    PontoAtendimento.loja_id == Sessao.loja_id,
                    PontoAtendimento.id == Sessao.ponto_id,
                ),
            )
            .where(
                Pedido.loja_id == ator.loja_id,
                Pedido.status.in_(("aguardando_confirmacao", "pronto")),
                Sessao.status.in_(STATUS_SESSAO_ATIVA),
            )
            .order_by(Pedido.criado_em)
            .limit(200)
        )
    ).all()
    itens: dict[uuid.UUID, list[PedidoItem]] = defaultdict(list)
    if linhas:
        for item in await db.scalars(
            select(PedidoItem)
            .where(
                PedidoItem.loja_id == ator.loja_id,
                PedidoItem.pedido_id.in_([p.id for p, _, _ in linhas]),
                PedidoItem.status == "normal",
            )
            .order_by(PedidoItem.criado_em)
        ):
            itens[item.pedido_id].append(item)
    saida = []
    for pedido, sessao, ponto in linhas:
        corpo = pedido_saida(pedido, itens[pedido.id]).model_dump(mode="json")
        corpo.update(
            sessao_id=str(sessao.id),
            pronto_em=pedido.pronto_em.isoformat() if pedido.pronto_em else None,
            ponto={"id": str(ponto.id), "tipo": ponto.tipo, "identificador": ponto.identificador},
        )
        saida.append(corpo)
    return saida


# --- Mesas ---------------------------------------------------------------------------


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


def _resumo_sessao(s: Sessao, extras: dict[str, Any]) -> dict[str, Any]:
    garcom = extras.get("garcom")
    return {
        "id": str(s.id),
        "status": s.status,
        "aberta_em": s.aberta_em.isoformat(),
        "nome_cliente": s.nome_cliente,
        "pessoas": s.pessoas,
        "total": str(s.total),
        "total_pago": str(s.total_pago),
        "nota_interna": s.nota_interna,
        # Desde quando a mesa não pede nada (o último pedido, ou a abertura).
        "ultimo_pedido_em": (extras.get("ultimo") or s.aberta_em).isoformat(),
        "parada": s.alerta_inatividade_em is not None,
        "chamados": sorted(extras.get("chamados", set())),
        "aguardando": extras.get("aguardando", 0),
        "prontos": extras.get("prontos", 0),
        "entrega": resumo_entrega(s.entrega),
        "garcom": {"id": str(s.garcom_id), "nome": garcom} if s.garcom_id else None,
    }


def _situacao(sessoes: list[dict[str, Any]], reservada: bool = False) -> str:
    """livre | reservada | ocupada | conta | chamado. Chamado de garçom tem
    prioridade, porque pede alguém indo à mesa agora. Mesa livre com reserva
    para daqui a pouco aparece como reservada."""
    if not sessoes:
        return "reservada" if reservada else "livre"
    if any("garcom" in s["chamados"] for s in sessoes):
        return "chamado"
    if any(s["status"] == "conta_solicitada" or "conta" in s["chamados"] for s in sessoes):
        return "conta"
    return "ocupada"


@router.get("/mesas")
async def listar_mesas(
    ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    """Pontos ativos com as sessões abertas. Mesa tem no máximo uma; balcão e
    totem podem ter várias (um pedido cada)."""
    pontos = list(
        await db.scalars(
            select(PontoAtendimento)
            .where(PontoAtendimento.loja_id == ator.loja_id, PontoAtendimento.ativo.is_(True))
            .order_by(PontoAtendimento.tipo, PontoAtendimento.identificador)
        )
    )
    sessoes = list(
        await db.scalars(
            select(Sessao)
            .where(Sessao.loja_id == ator.loja_id, Sessao.status.in_(STATUS_SESSAO_ATIVA))
            .order_by(Sessao.aberta_em)
        )
    )
    ids = [s.id for s in sessoes]
    extras: dict[uuid.UUID, dict[str, Any]] = defaultdict(dict)
    if ids:
        for sessao_id, tipo in await db.execute(
            select(Chamado.sessao_id, Chamado.tipo).where(
                Chamado.loja_id == ator.loja_id,
                Chamado.sessao_id.in_(ids),
                Chamado.status == "aberto",
            )
        ):
            extras[sessao_id].setdefault("chamados", set()).add(tipo)
        for sessao_id, status, n in await db.execute(
            select(Pedido.sessao_id, Pedido.status, func.count())
            .where(
                Pedido.loja_id == ator.loja_id,
                Pedido.sessao_id.in_(ids),
                Pedido.status.in_(("aguardando_confirmacao", "pronto")),
            )
            .group_by(Pedido.sessao_id, Pedido.status)
        ):
            chave = "aguardando" if status == "aguardando_confirmacao" else "prontos"
            extras[sessao_id][chave] = n
        for sessao_id, ultimo in await db.execute(
            select(Pedido.sessao_id, func.max(Pedido.criado_em))
            .where(
                Pedido.loja_id == ator.loja_id,
                Pedido.sessao_id.in_(ids),
                Pedido.status != "cancelado",
            )
            .group_by(Pedido.sessao_id)
        ):
            extras[sessao_id]["ultimo"] = ultimo
    garcons = {s.garcom_id for s in sessoes if s.garcom_id}
    if garcons:
        for uid, nome in await db.execute(
            select(Usuario.id, Usuario.nome).where(Usuario.id.in_(garcons))
        ):
            for s in sessoes:
                if s.garcom_id == uid:
                    extras[s.id]["garcom"] = nome
    por_ponto: dict[uuid.UUID, list[dict[str, Any]]] = defaultdict(list)
    for s in sessoes:
        por_ponto[s.ponto_id].append(_resumo_sessao(s, extras[s.id]))
    loja = await _loja(db, ator)
    proximas = await reservas.proximas_por_mesa(db, loja)
    return [
        {
            "id": str(p.id),
            "tipo": p.tipo,
            "identificador": p.identificador,
            "ambiente": p.ambiente,
            "lugares": p.lugares,
            "situacao": _situacao(por_ponto[p.id], p.id in proximas),
            "sessoes": por_ponto[p.id],
            "reserva": (
                {
                    "id": str(proximas[p.id].id),
                    "nome": proximas[p.id].nome,
                    "pessoas": proximas[p.id].pessoas,
                    "inicio": proximas[p.id].inicio.isoformat(),
                    "status": proximas[p.id].status,
                }
                if p.id in proximas
                else None
            ),
        }
        for p in pontos
    ]


async def _ponto(db: AsyncSession, loja_id: uuid.UUID, ponto_id: uuid.UUID) -> PontoAtendimento:
    ponto = await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.loja_id == loja_id, PontoAtendimento.id == ponto_id
        )
    )
    if ponto is None:
        raise ErroApi("nao_encontrado", "Ponto de atendimento não encontrado.", 404)
    return ponto


async def _sessao_detalhe(db: AsyncSession, sessao: Sessao) -> dict[str, Any]:
    ponto = await _ponto(db, sessao.loja_id, sessao.ponto_id)
    corpo = (await sessao_saida(db, sessao)).model_dump(mode="json")
    garcom = await db.get(Usuario, sessao.garcom_id) if sessao.garcom_id else None
    corpo.update(
        pessoas=sessao.pessoas,
        nota_interna=sessao.nota_interna,
        aberta_em=sessao.aberta_em.isoformat(),
        ponto={"id": str(ponto.id), "tipo": ponto.tipo, "identificador": ponto.identificador},
        garcom={"id": str(garcom.id), "nome": garcom.nome} if garcom else None,
    )
    return corpo


@router.get("/sessoes/{sessao_id}")
async def detalhar_sessao(
    sessao_id: uuid.UUID, ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    sessao = await atendimento.obter_sessao(db, ator.loja_id, sessao_id)
    return await _sessao_detalhe(db, sessao)


class SessaoAtualizar(BaseModel):
    pessoas: int | None = Field(default=None, ge=1, le=99)
    nome_cliente: str | None = Field(default=None, max_length=60)
    # Só a equipe vê.
    nota_interna: str | None = Field(default=None, max_length=200)

    @field_validator("nome_cliente", "nota_interna")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        return " ".join((v or "").split()) or None


@router.patch("/sessoes/{sessao_id}")
async def atualizar_sessao(
    sessao_id: uuid.UUID,
    entrada: SessaoAtualizar,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    sessao = await atendimento.obter_sessao(db, ator.loja_id, sessao_id)
    atendimento.exigir_ativa(sessao)
    for campo in entrada.model_fields_set:
        setattr(sessao, campo, getattr(entrada, campo))
    if "pessoas" in entrada.model_fields_set:
        # Couvert e consumação mínima são por pessoa.
        loja = await db.get(Loja, ator.loja_id)
        ponto = await _ponto(db, sessao.loja_id, sessao.ponto_id)
        assert loja is not None
        await recalcular_sessao(db, sessao, loja, ponto.tipo)
        if sessao.total_pago > sessao.total:
            raise ErroApi(
                "pago_maior_que_total",
                "Já foi pago mais do que o novo total. Estorne um pagamento antes.",
                409,
            )
    await db.commit()
    await atendimento.avisar_sessao(ator.loja_id, sessao, sessao.ponto_id)
    return await _sessao_detalhe(db, sessao)


# --- Garçom da mesa (gorjeta) ----------------------------------------------------------


class GarcomEntrada(BaseModel):
    # Vazio tira o garçom da conta.
    usuario_id: uuid.UUID | None


@router.get("/garcons")
async def listar_garcons(
    ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    """Quem pode ficar como garçom de uma mesa (equipe ativa do salão)."""
    usuarios = await db.scalars(
        select(Usuario)
        .where(
            Usuario.loja_id == ator.loja_id,
            Usuario.ativo.is_(True),
            Usuario.perfil.in_(AREAS["atendente"]),
        )
        .order_by(Usuario.nome)
    )
    return [{"id": str(u.id), "nome": u.nome, "perfil": u.perfil} for u in usuarios]


@router.put("/sessoes/{sessao_id}/garcom")
async def definir_garcom(
    sessao_id: uuid.UUID,
    entrada: GarcomEntrada,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Assumir a mesa (ou, para caixa, gerente e dono, passá-la a outro garçom).
    A taxa de serviço da conta entra no acerto de quem estiver aqui quando ela
    fechar."""
    sessao = await atendimento.obter_sessao(db, ator.loja_id, sessao_id)
    atendimento.exigir_ativa(sessao)
    novo = entrada.usuario_id
    if ator.perfil == "atendente" and novo not in (ator.usuario_id, None):
        raise ErroApi("proibido", "Você só pode assumir a mesa para você.", 403)
    if ator.perfil == "atendente" and novo is None and sessao.garcom_id != ator.usuario_id:
        raise ErroApi("proibido", "Só quem está na mesa pode soltá-la.", 403)
    if novo is not None:
        u = await db.scalar(
            select(Usuario).where(Usuario.loja_id == ator.loja_id, Usuario.id == novo)
        )
        if u is None or not u.ativo or u.perfil not in AREAS["atendente"]:
            raise ErroApi("garcom_invalido", "Escolha alguém ativo da equipe do salão.", 422)
    anterior = sessao.garcom_id
    sessao.garcom_id = novo
    registrar(
        db,
        ator.loja_id,
        "sessao.garcom",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=ator.usuario_id,
        dados={"de": str(anterior or ""), "para": str(novo or "")},
    )
    await db.commit()
    await atendimento.avisar_sessao(ator.loja_id, sessao, sessao.ponto_id)
    return await _sessao_detalhe(db, sessao)


# --- Cardápio e pedidos ---------------------------------------------------------------


@router.get("/cardapio")
async def cardapio(
    ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """O mesmo cardápio do cliente (com disponibilidade e horários)."""
    loja = await _loja(db, ator)
    estrutura = await limites.aplicar_no_cardapio(db, loja, await obter_estrutura(db, loja))
    return traduzir(aplicar_horario(estrutura, datetime.now(UTC)), None)


async def _lancar(
    db: AsyncSession,
    ator: Principal,
    ponto: PontoAtendimento,
    entrada: PedidoEntrada,
    chave: str,
    sessao: Sessao | None = None,
) -> JSONResponse:
    if not ponto.ativo:
        raise ErroApi("ponto_inativo", "Esse ponto está desativado.", 409)
    loja = await _loja(db, ator)
    pedido, sessao, criado = await criar_pedido(
        db,
        loja=loja,
        ponto=ponto,
        entrada=entrada,
        origem="atendente",
        idempotency_key=chave,
        criado_por=ator.usuario_id,
        sessao=sessao,
    )
    saida = await sessao_saida(db, sessao)
    corpo = PedidoCriado(pedido=next(p for p in saida.pedidos if p.id == pedido.id), sessao=saida)
    return JSONResponse(corpo.model_dump(mode="json"), status_code=201 if criado else 200)


@router.post("/pontos/{ponto_id}/pedidos", response_model=PedidoCriado)
async def lancar_no_ponto(
    ponto_id: uuid.UUID,
    entrada: PedidoEntrada,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
    idempotency_key: str | None = Header(default=None),
) -> JSONResponse:
    """Lança pela mesa: usa a conta aberta ou abre uma. No balcão, abre um
    pedido novo."""
    chave = validar_idempotency_key(idempotency_key)
    return await _lancar(db, ator, await _ponto(db, ator.loja_id, ponto_id), entrada, chave)


@router.post("/sessoes/{sessao_id}/pedidos", response_model=PedidoCriado)
async def lancar_na_sessao(
    sessao_id: uuid.UUID,
    entrada: PedidoEntrada,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
    idempotency_key: str | None = Header(default=None),
) -> JSONResponse:
    chave = validar_idempotency_key(idempotency_key)
    sessao = await atendimento.obter_sessao(db, ator.loja_id, sessao_id)
    ponto = await _ponto(db, ator.loja_id, sessao.ponto_id)
    return await _lancar(db, ator, ponto, entrada, chave, sessao)


async def _pedido(db: AsyncSession, loja_id: uuid.UUID, pedido_id: uuid.UUID) -> Pedido:
    pedido = await db.scalar(
        select(Pedido).where(Pedido.loja_id == loja_id, Pedido.id == pedido_id)
    )
    if pedido is None:
        raise ErroApi("nao_encontrado", "Pedido não encontrado.", 404)
    return pedido


async def _item(db: AsyncSession, loja_id: uuid.UUID, item_id: uuid.UUID) -> PedidoItem:
    item = await db.scalar(
        select(PedidoItem).where(PedidoItem.loja_id == loja_id, PedidoItem.id == item_id)
    )
    if item is None:
        raise ErroApi("nao_encontrado", "Item não encontrado.", 404)
    return item


@router.post("/pedidos/{pedido_id}/confirmar")
async def confirmar(
    pedido_id: uuid.UUID, ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    pedido = await _pedido(db, ator.loja_id, pedido_id)
    await atendimento.confirmar_pedido(
        db, loja=await _loja(db, ator), pedido=pedido, usuario_id=ator.usuario_id
    )
    sessao = await atendimento.obter_sessao(db, ator.loja_id, pedido.sessao_id)
    return await _sessao_detalhe(db, sessao)


class UrgenciaEntrada(BaseModel):
    urgente: bool


@router.put("/pedidos/{pedido_id}/urgente")
async def marcar_urgente(
    pedido_id: uuid.UUID,
    entrada: UrgenciaEntrada,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Pedido urgente vai para o topo da cozinha. Só antes de ficar pronto."""
    pedido = await _pedido(db, ator.loja_id, pedido_id)
    if pedido.status not in ("aguardando_confirmacao", "recebido", "em_preparo"):
        raise ErroApi("status_invalido", "Este pedido já saiu da cozinha.", 409)
    sessao = await atendimento.obter_sessao(db, ator.loja_id, pedido.sessao_id)
    if pedido.urgente != entrada.urgente:
        pedido.urgente = entrada.urgente
        registrar(
            db,
            ator.loja_id,
            "pedido.urgente" if entrada.urgente else "pedido.sem_urgencia",
            ref_tabela="pedido",
            ref_id=pedido.id,
            usuario_id=ator.usuario_id,
            dados={"numero": pedido.numero},
        )
        await db.commit()
        await avisar_pedido(pedido, sessao.ponto_id, "pedido.atualizado")
    return await _sessao_detalhe(db, sessao)


class Cancelamento(BaseModel):
    motivo: str = Field(max_length=200)

    @field_validator("motivo")
    @classmethod
    def _exigir(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 3:
            raise ValueError("Informe o motivo.")
        return v


@router.post("/pedidos/{pedido_id}/cancelar")
async def cancelar_pedido(
    pedido_id: uuid.UUID,
    entrada: Cancelamento,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    pedido = await _pedido(db, ator.loja_id, pedido_id)
    _, sessao = await atendimento.cancelar_pedido(
        db,
        loja=await _loja(db, ator),
        pedido=pedido,
        motivo=entrada.motivo,
        usuario_id=ator.usuario_id,
    )
    return await _sessao_detalhe(db, sessao)


@router.post("/itens/{item_id}/cancelar")
async def cancelar_item(
    item_id: uuid.UUID,
    entrada: Cancelamento,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    item = await _item(db, ator.loja_id, item_id)
    _, sessao = await atendimento.cancelar_item(
        db,
        loja=await _loja(db, ator),
        item=item,
        motivo=entrada.motivo,
        usuario_id=ator.usuario_id,
    )
    return await _sessao_detalhe(db, sessao)


@router.post("/itens/{item_id}/cortesia")
async def dar_cortesia(
    item_id: uuid.UUID,
    entrada: Cancelamento,
    ator: Principal = Depends(gerencia),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """O item sai de graça (gerente ou dono, com motivo)."""
    sessao = await atendimento.definir_cortesia(
        db,
        loja=await _loja(db, ator),
        item=await _item(db, ator.loja_id, item_id),
        motivo=entrada.motivo,
        usuario_id=ator.usuario_id,
    )
    return await _sessao_detalhe(db, sessao)


@router.delete("/itens/{item_id}/cortesia")
async def desfazer_cortesia(
    item_id: uuid.UUID, ator: Principal = Depends(gerencia), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    sessao = await atendimento.definir_cortesia(
        db,
        loja=await _loja(db, ator),
        item=await _item(db, ator.loja_id, item_id),
        motivo=None,
        usuario_id=ator.usuario_id,
    )
    return await _sessao_detalhe(db, sessao)


# --- Transferir e juntar --------------------------------------------------------------


class Transferencia(BaseModel):
    ponto_id: uuid.UUID


@router.post("/sessoes/{sessao_id}/transferir")
async def transferir(
    sessao_id: uuid.UUID,
    entrada: Transferencia,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    sessao = await atendimento.obter_sessao(db, ator.loja_id, sessao_id)
    destino = await _ponto(db, ator.loja_id, entrada.ponto_id)
    await atendimento.transferir(
        db, loja=await _loja(db, ator), sessao=sessao, destino=destino, usuario_id=ator.usuario_id
    )
    return await _sessao_detalhe(db, sessao)


class MoverItens(BaseModel):
    ponto_id: uuid.UUID
    itens: list[uuid.UUID] = Field(min_length=1, max_length=100)
    # Só parte do item: {"id do item": "1"}. Sem isso, vai inteiro.
    quantidades: dict[uuid.UUID, Decimal] = Field(default_factory=dict, max_length=100)


@router.post("/sessoes/{sessao_id}/mover-itens")
async def mover_itens(
    sessao_id: uuid.UUID,
    entrada: MoverItens,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Passa alguns itens para a conta de outra mesa. Devolve a conta de origem."""
    sessao = await atendimento.obter_sessao(db, ator.loja_id, sessao_id)
    destino = await _ponto(db, ator.loja_id, entrada.ponto_id)
    await atendimento.mover_itens(
        db,
        loja=await _loja(db, ator),
        sessao=sessao,
        destino=destino,
        item_ids=list(dict.fromkeys(entrada.itens)),
        quantidades=entrada.quantidades,
        usuario_id=ator.usuario_id,
    )
    return await _sessao_detalhe(db, sessao)


class Juncao(BaseModel):
    destino_id: uuid.UUID
    origens: list[uuid.UUID] = Field(min_length=1, max_length=20)


@router.post("/sessoes/juntar")
async def juntar(
    entrada: Juncao, ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    destino = await atendimento.obter_sessao(db, ator.loja_id, entrada.destino_id)
    origens = [
        await atendimento.obter_sessao(db, ator.loja_id, i) for i in dict.fromkeys(entrada.origens)
    ]
    await atendimento.juntar(
        db, loja=await _loja(db, ator), destino=destino, origens=origens, usuario_id=ator.usuario_id
    )
    return await _sessao_detalhe(db, destino)
