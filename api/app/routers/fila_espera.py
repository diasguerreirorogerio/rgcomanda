"""Lista de espera.

- Cliente (sem login): `/publico/lojas/{slug}/fila` pelo QR da porta (`/f/<slug>`)
  e `/publico/fila/{token}` para ver a posição ou desistir.
- Equipe (atendente, caixa, gerente, dono): `/atendente/fila`.
- Admin: `/admin/fila/config`.
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.erros import ErroApi
from app.models import FilaEspera, Loja, PontoAtendimento
from app.perfis import AREAS
from app.ratelimit import limitar
from app.services import fila_espera as fila
from app.services.qrcodes import data_uri_png
from app.tenancy import Principal, ativar_loja, db_loja, exigir_perfil

router_publico = APIRouter(prefix="/publico", tags=["público: lista de espera"])
router_equipe = APIRouter(prefix="/atendente/fila", tags=["atendente: lista de espera"])
router_admin = APIRouter(prefix="/admin/fila", tags=["admin: lista de espera"])
salao = exigir_perfil(*AREAS["atendente"])
admin = exigir_perfil(*AREAS["admin"])


def _ip(request: Request) -> str:
    return request.client.host if request.client else "desconhecido"


def _base() -> str:
    return get_settings().public_base_url.rstrip("/")


async def _loja_por_slug(db: AsyncSession, slug: str) -> Loja:
    loja = await db.scalar(select(Loja).where(Loja.slug == slug.lower(), Loja.ativo.is_(True)))
    if loja is None:
        raise ErroApi("loja_nao_encontrada", "Loja não encontrada.", 404)
    await ativar_loja(db, loja.id)
    return loja


# --- Cliente ----------------------------------------------------------------------------


class EntrarNaFila(BaseModel):
    nome: str = Field(min_length=2, max_length=60)
    telefone: str = Field(min_length=10, max_length=20)
    pessoas: int = Field(ge=1, le=99)
    observacao: str | None = Field(default=None, max_length=200)


@router_publico.get("/lojas/{slug}/fila")
async def ver_fila_da_loja(slug: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    loja = await _loja_por_slug(db, slug)
    dados = fila.publico(loja, await fila.contar_aguardando(db, loja.id))
    if not dados["ativo"]:
        raise ErroApi("fila_desligada", "Esta loja não está com lista de espera.", 404)
    return dados


async def _minha(db: AsyncSession, f: FilaEspera, loja: Loja) -> dict[str, Any]:
    mesa = None
    if f.ponto_id and f.status in ("chamado", "sentou"):
        ponto = await db.get(PontoAtendimento, f.ponto_id)
        mesa = ponto.identificador if ponto else None
    return {
        **fila.saida(
            f,
            posicao=await fila.posicao(db, f),
            mesa=mesa,
            completo=False,
            minutos_por_grupo=int(fila.config_fila(loja)["minutos_por_grupo"]),
        ),
        "loja": {"nome": loja.nome, "slug": loja.slug, "cor_primaria": loja.cor_primaria},
    }


@router_publico.post("/lojas/{slug}/fila", status_code=201)
async def entrar(
    slug: str, entrada: EntrarNaFila, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    loja = await _loja_por_slug(db, slug)
    await limitar(f"fila:ip:{_ip(request)}", 5)
    await limitar(f"fila:loja:{loja.id}", 120)
    f = await fila.entrar(
        db,
        loja,
        nome=entrada.nome,
        telefone=entrada.telefone,
        pessoas=entrada.pessoas,
        observacao=entrada.observacao,
        origem="qr",
    )
    await db.commit()
    await fila.avisar(loja.id, f)
    return {**await _minha(db, f, loja), "token": f.token, "link": f"{_base()}/fila/{f.token}"}


async def _do_token(db: AsyncSession, token: str) -> tuple[FilaEspera, Loja]:
    f, loja = await fila.por_token(db, token)
    await ativar_loja(db, loja.id)
    f = await db.scalar(select(FilaEspera).where(FilaEspera.id == f.id))
    return f, loja


@router_publico.get("/fila/{token}")
async def ver_meu_lugar(token: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    f, loja = await _do_token(db, token)
    return await _minha(db, f, loja)


@router_publico.post("/fila/{token}/desistir")
async def desistir(token: str, request: Request, db: AsyncSession = Depends(get_db)) -> dict:
    await limitar(f"fila:desistir:{_ip(request)}", 10)
    f, loja = await _do_token(db, token)
    if f.status not in fila.ATIVOS:
        raise ErroApi("fila_encerrada", "Este lugar na fila já foi encerrado.", 409)
    await fila.mudar(db, loja, f, status="desistiu", usuario_id=None)
    await db.commit()
    await fila.avisar(loja.id, f)
    return await _minha(db, f, loja)


# --- Equipe -----------------------------------------------------------------------------


class FilaEquipe(BaseModel):
    nome: str = Field(min_length=2, max_length=60)
    telefone: str | None = Field(default=None, max_length=20)
    pessoas: int = Field(ge=1, le=99)
    observacao: str | None = Field(default=None, max_length=200)


class FilaMudar(BaseModel):
    status: Literal["aguardando", "chamado", "sentou", "desistiu", "nao_veio"]
    ponto_id: uuid.UUID | None = None


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


async def _visao_equipe(db: AsyncSession, loja: Loja) -> dict[str, Any]:
    c = fila.config_fila(loja)
    linhas = await fila.lista(db, loja.id)
    saida = []
    n = 0
    for f, mesa in linhas:
        pos = None
        if f.status == "aguardando":
            n += 1
            pos = n
        saida.append(
            fila.saida(f, posicao=pos, mesa=mesa, minutos_por_grupo=int(c["minutos_por_grupo"]))
        )
    livres = await fila.mesas_livres(db, loja.id)
    return {
        "ativo": bool(c["ativo"]),
        "tolerancia_min": c["tolerancia_min"],
        "fila": saida,
        "mesas_livres": [{"id": str(p.id), "identificador": p.identificador} for p in livres],
    }


@router_equipe.get("")
async def listar(
    ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return await _visao_equipe(db, await _loja(db, ator))


@router_equipe.post("", status_code=201)
async def por_na_fila(
    entrada: FilaEquipe, ator: Principal = Depends(salao), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    f = await fila.entrar(
        db,
        loja,
        nome=entrada.nome,
        telefone=(entrada.telefone or "").strip() or None,
        pessoas=entrada.pessoas,
        observacao=entrada.observacao,
        origem="equipe",
        usuario_id=ator.usuario_id,
    )
    await db.commit()
    await fila.avisar(loja.id, f)
    return {**fila.saida(f, posicao=await fila.posicao(db, f)), "link": f"{_base()}/fila/{f.token}"}


@router_equipe.patch("/{fila_id}")
async def mudar(
    fila_id: uuid.UUID,
    entrada: FilaMudar,
    ator: Principal = Depends(salao),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    f = await db.scalar(
        select(FilaEspera)
        .where(FilaEspera.loja_id == loja.id, FilaEspera.id == fila_id)
        .with_for_update()
    )
    if f is None:
        raise ErroApi("nao_encontrado", "Lugar na fila não encontrado.", 404)
    await fila.mudar(
        db, loja, f, status=entrada.status, usuario_id=ator.usuario_id, ponto_id=entrada.ponto_id
    )
    await db.commit()
    await fila.avisar(loja.id, f)
    return await _visao_equipe(db, loja)


# --- Admin ------------------------------------------------------------------------------


class ConfigFila(BaseModel):
    ativo: bool
    max_pessoas: int = Field(default=12, ge=1, le=99)
    max_aguardando: int = Field(default=50, ge=0, le=500)
    minutos_por_grupo: int = Field(default=8, ge=1, le=120)
    tolerancia_min: int = Field(default=10, ge=1, le=120)
    texto_chamada: str = Field(default=fila.TEXTO_CHAMADA, min_length=5, max_length=500)


def _config_saida(loja: Loja) -> dict[str, Any]:
    link = f"{_base()}/f/{loja.slug}"
    return {
        **ConfigFila.model_validate(fila.config_fila(loja)).model_dump(),
        "link": link,
        "qr": data_uri_png(link),
    }


@router_admin.get("/config")
async def ver_config(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _config_saida(await _loja(db, ator))


@router_admin.put("/config")
async def salvar_config(
    entrada: ConfigFila, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await db.scalar(select(Loja).where(Loja.id == ator.loja_id).with_for_update())
    loja.config = {**(loja.config or {}), "fila_espera": entrada.model_dump()}
    await db.commit()
    await db.refresh(loja)
    return _config_saida(loja)
