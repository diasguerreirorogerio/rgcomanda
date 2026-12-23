"""Impressão térmica direta.

- Admin (dono, gerente): cadastra impressoras, escolhe os setores e gera o
  token que o agente local usa. O token aparece uma vez só.
- Agente (`Authorization: Bearer <token>`): busca os pedidos novos dos seus
  setores e confirma o que imprimiu. Cada pedido sai uma vez por impressora;
  "reimprimir" no painel libera de novo.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.erros import ErroApi
from app.models import (
    ImpressaoFeita,
    Impressora,
    Loja,
    Pedido,
    PedidoItem,
    PontoAtendimento,
    Sessao,
)
from app.models.atendimento import PREPARAR_EM
from app.perfis import AREAS
from app.ratelimit import limitar
from app.tenancy import Principal, ativar_loja, db_loja, exigir_perfil

router_admin = APIRouter(prefix="/admin/impressoras", tags=["admin: impressoras"])
router_agente = APIRouter(prefix="/impressao", tags=["impressão (agente local)"])
router_painel = APIRouter(prefix="/painel", tags=["painel da cozinha"])
admin = exigir_perfil(*AREAS["admin"])
painel = exigir_perfil(*AREAS["painel"])

SETORES = ("cozinha", "chapa", "bar", "balcao")
Setor = Literal["cozinha", "chapa", "bar", "balcao"]
JANELA = timedelta(hours=6)  # pedidos mais antigos não saem (agente desligado à noite)
EM_PRODUCAO = ("recebido", "em_preparo", "pronto", "entregue")
PREFIXO = "rgci_"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _novo_token() -> str:
    return PREFIXO + secrets.token_urlsafe(32)


# --- Admin -------------------------------------------------------------------------------


class ImpressoraEntrada(BaseModel):
    nome: str = Field(min_length=2, max_length=60)
    setores: list[Setor] = Field(default_factory=list)
    colunas: Literal[32, 42, 48] = 48
    ativo: bool = True


class ImpressoraAtualizar(BaseModel):
    nome: str | None = Field(default=None, min_length=2, max_length=60)
    setores: list[Setor] | None = None
    colunas: Literal[32, 42, 48] | None = None
    ativo: bool | None = None


def _saida(i: Impressora, token: str | None = None) -> dict[str, Any]:
    corpo = {
        "id": str(i.id),
        "nome": i.nome,
        "setores": i.setores,
        "colunas": i.colunas,
        "ativo": i.ativo,
        "ultimo_contato_em": i.ultimo_contato_em.isoformat() if i.ultimo_contato_em else None,
        "agente": i.agente,
    }
    if token:
        corpo["token"] = token  # só na criação e ao gerar outro
    return corpo


async def _impressora(db: AsyncSession, loja_id: uuid.UUID, id_: uuid.UUID) -> Impressora:
    i = await db.scalar(
        select(Impressora).where(Impressora.loja_id == loja_id, Impressora.id == id_)
    )
    if i is None:
        raise ErroApi("nao_encontrado", "Impressora não encontrada.", 404)
    return i


@router_admin.get("")
async def listar(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    return [
        _saida(i)
        for i in await db.scalars(
            select(Impressora).where(Impressora.loja_id == ator.loja_id).order_by(Impressora.nome)
        )
    ]


@router_admin.post("", status_code=201)
async def criar(
    dados: ImpressoraEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    token = _novo_token()
    i = Impressora(
        loja_id=ator.loja_id,
        nome=dados.nome.strip(),
        setores=sorted(set(dados.setores)),
        colunas=dados.colunas,
        ativo=dados.ativo,
        token_hash=_hash(token),
    )
    db.add(i)
    await db.commit()
    return _saida(i, token)


@router_admin.patch("/{impressora_id}")
async def atualizar(
    impressora_id: uuid.UUID,
    dados: ImpressoraAtualizar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    i = await _impressora(db, ator.loja_id, impressora_id)
    for campo, valor in dados.model_dump(exclude_unset=True).items():
        if valor is None:
            continue
        if campo == "setores":
            valor = sorted(set(valor))
        setattr(i, campo, valor.strip() if campo == "nome" else valor)
    await db.commit()
    return _saida(i)


@router_admin.post("/{impressora_id}/token")
async def gerar_token(
    impressora_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Gera outro token: o anterior para de funcionar na hora."""
    i = await _impressora(db, ator.loja_id, impressora_id)
    token = _novo_token()
    i.token_hash = _hash(token)
    await db.commit()
    return _saida(i, token)


@router_admin.delete("/{impressora_id}", status_code=204)
async def excluir(
    impressora_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    i = await _impressora(db, ator.loja_id, impressora_id)
    await db.delete(i)
    await db.commit()
    return Response(status_code=204)


# --- Painel: reimprimir ------------------------------------------------------------------


@router_painel.post("/pedidos/{pedido_id}/reimprimir", status_code=202)
async def reimprimir(
    pedido_id: uuid.UUID, ator: Principal = Depends(painel), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Libera o pedido para as impressoras imprimirem de novo."""
    r = await db.execute(
        delete(ImpressaoFeita).where(
            ImpressaoFeita.loja_id == ator.loja_id, ImpressaoFeita.pedido_id == pedido_id
        )
    )
    await db.commit()
    return {"liberado": r.rowcount}


# --- Agente --------------------------------------------------------------------------


async def _agente(
    request: Request,
    db: AsyncSession = Depends(get_db),
    authorization: str | None = Header(default=None),
) -> tuple[Impressora, Loja, AsyncSession]:
    token = (authorization or "").removeprefix("Bearer ").strip()
    if not token.startswith(PREFIXO) or len(token) > 100:
        raise ErroApi("token_invalido", "Token de impressora inválido.", 401)
    ip = request.client.host if request.client else "?"
    await limitar(f"impressao:ip:{ip}", 120)
    linha = (
        await db.execute(
            select(Impressora, Loja)
            .join(Loja, Loja.id == Impressora.loja_id)
            .where(Impressora.token_hash == _hash(token))
        )
    ).first()
    if linha is None or not linha[0].ativo or not linha[1].ativo:
        raise ErroApi("token_invalido", "Token de impressora inválido ou desativado.", 401)
    impressora, loja = linha
    await ativar_loja(db, loja.id)
    return impressora, loja, db


def _entrega(entrega: dict[str, Any] | None, fuso: ZoneInfo) -> dict[str, Any] | None:
    if not entrega or not entrega.get("agendado_para"):
        return entrega
    hora = datetime.fromisoformat(entrega["agendado_para"]).astimezone(fuso)
    return {**entrega, "agendado_texto": hora.strftime("%d/%m %H:%M")}


class Confirmacao(BaseModel):
    pedidos: list[uuid.UUID] = Field(max_length=200)
    agente: dict[str, str] | None = None


@router_agente.get("/pendentes")
async def pendentes(
    contexto: tuple[Impressora, Loja, AsyncSession] = Depends(_agente),
) -> dict[str, Any]:
    """Pedidos em produção dos setores desta impressora que ela ainda não imprimiu."""
    impressora, loja, db = contexto
    agora = datetime.now(UTC)
    impressora.ultimo_contato_em = agora
    corte = max(agora - JANELA, impressora.criado_em)
    setores = impressora.setores or list(SETORES)
    ja = select(ImpressaoFeita.pedido_id).where(
        ImpressaoFeita.loja_id == loja.id, ImpressaoFeita.impressora_id == impressora.id
    )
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
                Pedido.loja_id == loja.id,
                Pedido.status.in_(EM_PRODUCAO),
                # Agendado só sai no papel na hora de preparar.
                func.coalesce(PREPARAR_EM, agora) <= agora,
                func.greatest(Pedido.atualizado_em, PREPARAR_EM) >= corte,
                Pedido.id.not_in(ja),
            )
            .order_by(Pedido.criado_em)
            .limit(50)
        )
    ).all()
    itens: dict[uuid.UUID, list[PedidoItem]] = {}
    if linhas:
        for i in await db.scalars(
            select(PedidoItem)
            .where(
                PedidoItem.loja_id == loja.id,
                PedidoItem.pedido_id.in_([p.id for p, _, _ in linhas]),
                PedidoItem.status == "normal",
                PedidoItem.setor_preparo.in_(setores),
            )
            .order_by(PedidoItem.criado_em)
        ):
            itens.setdefault(i.pedido_id, []).append(i)
    fuso = ZoneInfo(loja.fuso)
    pedidos = []
    sem_itens = []
    for p, s, ponto in linhas:
        dos_setores = itens.get(p.id)
        if not dos_setores:
            sem_itens.append(p.id)  # nada para esta impressora: não volta mais
            continue
        pedidos.append(
            {
                "id": str(p.id),
                "numero": p.numero,
                "hora": p.criado_em.astimezone(fuso).strftime("%d/%m %H:%M"),
                "ponto": ponto.identificador,
                "tipo_ponto": ponto.tipo,
                "origem": p.origem,
                "nome_cliente": p.nome_cliente or s.nome_cliente,
                "entrega": _entrega(s.entrega, fuso),
                "observacao": p.observacao,
                "itens": [
                    {
                        "nome": i.nome_snapshot,
                        "quantidade": str(i.quantidade),
                        "unidade": i.unidade,
                        "adicionais": [a["nome"] for a in i.adicionais_snapshot],
                        "inclui": [
                            f"{c['quantidade']}x {c['nome']}" for c in (i.componentes or [])
                        ],
                        "observacao": i.observacao,
                        "setor": i.setor_preparo,
                    }
                    for i in dos_setores
                ],
            }
        )
    if sem_itens:
        await db.execute(
            insert(ImpressaoFeita)
            .values(
                [
                    {"loja_id": loja.id, "impressora_id": impressora.id, "pedido_id": pid}
                    for pid in sem_itens
                ]
            )
            .on_conflict_do_nothing()
        )
    await db.commit()
    return {
        "loja": loja.nome,
        "impressora": impressora.nome,
        "colunas": impressora.colunas,
        "pedidos": pedidos,
    }


@router_agente.post("/confirmar")
async def confirmar(
    entrada: Confirmacao,
    contexto: tuple[Impressora, Loja, AsyncSession] = Depends(_agente),
) -> dict[str, int]:
    """O agente avisa o que saiu no papel. Repetir não duplica."""
    impressora, loja, db = contexto
    impressora.ultimo_contato_em = datetime.now(UTC)
    if entrada.agente:
        impressora.agente = {k[:20]: v[:60] for k, v in list(entrada.agente.items())[:5]}
    ids = set(entrada.pedidos)
    if ids:
        validos = set(
            await db.scalars(select(Pedido.id).where(Pedido.loja_id == loja.id, Pedido.id.in_(ids)))
        )
        if validos:
            await db.execute(
                insert(ImpressaoFeita)
                .values(
                    [
                        {"loja_id": loja.id, "impressora_id": impressora.id, "pedido_id": pid}
                        for pid in validos
                    ]
                )
                .on_conflict_do_nothing()
            )
    else:
        validos = set()
    await db.commit()
    return {"confirmados": len(validos)}
