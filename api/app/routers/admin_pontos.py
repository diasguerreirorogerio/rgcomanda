"""Admin: pontos de atendimento (mesas, balcão, totem) e QR Codes."""

import re
import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, PontoAtendimento, Sessao
from app.perfis import AREAS
from app.schemas.pontos import PontoAtualizar, PontoCriar, PontoLote, PontoSaida
from app.services.qrcodes import (
    gerar_qr_token,
    ler_logo,
    pdf_dos_pontos,
    png_do_ponto,
    url_do_ponto,
)
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin/pontos", tags=["admin: pontos e QR"])
admin = exigir_perfil(*AREAS["admin"])

MAX_PONTOS = 500


def _saida(p: PontoAtendimento) -> PontoSaida:
    s = PontoSaida.model_validate(p)
    s.url = url_do_ponto(p)
    return s


def _duplicado(nome: str) -> ErroApi:
    return ErroApi("identificador_em_uso", f"Já existe um ponto chamado “{nome}”.", 409)


async def _obter(db: AsyncSession, id_: uuid.UUID, loja_id: uuid.UUID) -> PontoAtendimento:
    p = await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.id == id_,
            PontoAtendimento.loja_id == loja_id,
            PontoAtendimento.tipo != "online",
        )
    )
    if p is None:
        raise ErroApi("nao_encontrado", "Ponto de atendimento não encontrado.", 404)
    return p


async def _listar(db: AsyncSession, loja_id: uuid.UUID) -> list[PontoAtendimento]:
    pontos = list(
        await db.scalars(
            # O ponto "Pedido online" é da loja toda e se gerencia em Configurações.
            select(PontoAtendimento).where(
                PontoAtendimento.loja_id == loja_id, PontoAtendimento.tipo != "online"
            )
        )
    )

    # Ordem natural: "Mesa 2" antes de "Mesa 10".
    def chave(p: PontoAtendimento) -> tuple:
        partes = re.split(r"(\d+)", p.identificador.lower())
        return (p.tipo != "mesa", [int(x) if x.isdigit() else x for x in partes])

    return sorted(pontos, key=chave)


async def _contar(db: AsyncSession, loja_id: uuid.UUID) -> int:
    return await db.scalar(
        select(func.count())
        .select_from(PontoAtendimento)
        .where(PontoAtendimento.loja_id == loja_id, PontoAtendimento.tipo != "online")
    )


@router.get("", response_model=list[PontoSaida])
async def listar(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[PontoSaida]:
    return [_saida(p) for p in await _listar(db, ator.loja_id)]


@router.post("", response_model=PontoSaida, status_code=201)
async def criar(
    dados: PontoCriar, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> PontoSaida:
    if await _contar(db, ator.loja_id) >= MAX_PONTOS:
        raise ErroApi("limite_pontos", f"Limite de {MAX_PONTOS} pontos por loja.", 409)
    p = PontoAtendimento(loja_id=ator.loja_id, qr_token=gerar_qr_token(), **dados.model_dump())
    db.add(p)
    try:
        await db.commit()
    except IntegrityError as e:
        raise _duplicado(dados.identificador) from e
    return _saida(p)


@router.post("/lote", response_model=list[PontoSaida], status_code=201)
async def criar_lote(
    dados: PontoLote, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[PontoSaida]:
    existentes = {p.identificador.lower() for p in await _listar(db, ator.loja_id)}
    novos = [n for n in dados.identificadores() if n.lower() not in existentes]
    if len(existentes) + len(novos) > MAX_PONTOS:
        raise ErroApi("limite_pontos", f"Limite de {MAX_PONTOS} pontos por loja.", 409)
    pontos = [
        PontoAtendimento(
            loja_id=ator.loja_id,
            tipo=dados.tipo,
            identificador=n,
            qr_token=gerar_qr_token(),
            ambiente=dados.ambiente,
            lugares=dados.lugares,
        )
        for n in novos
    ]
    db.add_all(pontos)
    await db.commit()
    return [_saida(p) for p in pontos]


@router.patch("/{ponto_id}", response_model=PontoSaida)
async def atualizar(
    ponto_id: uuid.UUID,
    dados: PontoAtualizar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> PontoSaida:
    p = await _obter(db, ponto_id, ator.loja_id)
    for campo, valor in dados.model_dump(exclude_unset=True).items():
        if valor is not None or campo in ("ambiente", "lugares"):
            setattr(p, campo, valor)
    try:
        await db.commit()
    except IntegrityError as e:
        raise _duplicado(dados.identificador or "") from e
    return _saida(p)


@router.post("/{ponto_id}/regenerar-token", response_model=PontoSaida)
async def regenerar_token(
    ponto_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> PontoSaida:
    """Invalida o QR antigo (ex.: foto do QR circulando). É preciso reimprimir."""
    p = await _obter(db, ponto_id, ator.loja_id)
    p.qr_token = gerar_qr_token()
    await db.commit()
    return _saida(p)


@router.delete("/{ponto_id}", status_code=204)
async def excluir(
    ponto_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    p = await _obter(db, ponto_id, ator.loja_id)
    tem_historico = await db.scalar(
        select(exists().where(Sessao.loja_id == ator.loja_id, Sessao.ponto_id == p.id))
    )
    if tem_historico:
        raise ErroApi(
            "ponto_com_historico",
            "Este ponto já teve atendimentos. Desative-o em vez de excluir.",
            409,
        )
    await db.delete(p)
    await db.commit()
    return Response(status_code=204)


@router.get("/qrcodes.pdf")
async def qrcodes_pdf(
    ids: list[uuid.UUID] | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    """Folha A4 com 6 QR Codes por página. Sem `ids`: todos os pontos ativos."""
    pontos = await _listar(db, ator.loja_id)
    if ids:
        escolhidos = set(ids)
        pontos = [p for p in pontos if p.id in escolhidos]
    else:
        pontos = [p for p in pontos if p.ativo]
    if not pontos:
        raise ErroApi("sem_pontos", "Nenhum ponto de atendimento para imprimir.", 404)
    loja = await db.get(Loja, ator.loja_id)
    return Response(
        pdf_dos_pontos(loja, pontos, await ler_logo(loja)),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="qrcodes.pdf"'},
    )


@router.get("/{ponto_id}/qrcode.png")
async def qrcode_png(
    ponto_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    p = await _obter(db, ponto_id, ator.loja_id)
    nome = "".join(c if c.isalnum() else "-" for c in p.identificador.lower()).strip("-")
    return Response(
        png_do_ponto(p),
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="qrcode-{nome or "ponto"}.png"'},
    )
