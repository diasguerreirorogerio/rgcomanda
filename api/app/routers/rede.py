"""Filiais: o superadmin monta a rede; o dono vê as lojas e o relatório somado."""

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.erros import ErroApi
from app.models import Loja, Rede, Usuario
from app.perfis import AREAS
from app.routers.auth import _gravar_cookie as gravar_cookie_refresh
from app.schemas.auth import TokenSaida
from app.services import auth as servico_auth
from app.services import rede as svc
from app.services.aparelhos import descrever
from app.tenancy import Principal, exigir_perfil

router_admin = APIRouter(prefix="/admin/rede", tags=["admin: filiais"])
router_plataforma = APIRouter(prefix="/plataforma/redes", tags=["plataforma"])

dono = exigir_perfil("dono")
superadmin = exigir_perfil(*AREAS["plataforma"])


@router_admin.get("")
async def minha_rede(
    ator: Principal = Depends(dono), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    rede, lojas = await svc.da_loja(db, ator.loja_id)  # type: ignore[arg-type]
    return {"id": str(rede.id), "nome": rede.nome, "lojas": [svc.loja_saida(x) for x in lojas]}


@router_admin.get("/relatorio")
async def relatorio_da_rede(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    ator: Principal = Depends(dono),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Resumo de cada loja da rede e a soma de todas no período."""
    rede, lojas = await svc.da_loja(db, ator.loja_id)  # type: ignore[arg-type]
    cabecalho = {"id": str(rede.id), "nome": rede.nome}
    db.expunge_all()
    await db.rollback()  # cada loja é lida na sua própria sessão
    return {"rede": cabecalho, **await svc.relatorio(lojas, de, ate)}


@router_admin.post("/entrar/{loja_id}", response_model=TokenSaida)
async def entrar_na_filial(
    loja_id: uuid.UUID,
    request: Request,
    response: Response,
    ator: Principal = Depends(dono),
    db: AsyncSession = Depends(get_db),
) -> TokenSaida:
    """Troca para outra loja da rede sem digitar a senha de novo. Só vale se o
    dono também tem acesso de dono lá (mesmo e-mail, usuário ativo)."""
    _, lojas = await svc.da_loja(db, ator.loja_id)  # type: ignore[arg-type]
    alvo = next((x for x in lojas if x.id == loja_id), None)
    if alvo is None:
        raise ErroApi("nao_encontrado", "Esta loja não é da sua rede.", 404)
    if not alvo.ativo:
        raise ErroApi("loja_suspensa", "Esta loja está suspensa.", 403)
    usuario = await db.scalar(
        select(Usuario).where(
            Usuario.loja_id == alvo.id,
            Usuario.email == ator.email,
            Usuario.perfil == "dono",
            Usuario.ativo.is_(True),
        )
    )
    if usuario is None:
        raise ErroApi(
            "sem_acesso_na_filial",
            "Você não tem acesso de dono nesta loja com o mesmo e-mail.",
            403,
        )
    saida, refresh = await servico_auth._emitir(
        db,
        usuario,
        alvo,
        familia=uuid.uuid4(),
        aparelho=descrever(request.headers.get("user-agent")),
    )
    await db.commit()
    gravar_cookie_refresh(response, refresh)
    return saida


# --- Plataforma -----------------------------------------------------------------------


class RedeEntrada(BaseModel):
    nome: str = Field(min_length=2, max_length=120)


class LojasDaRede(BaseModel):
    lojas: list[uuid.UUID] = Field(max_length=200)


async def _rede_saida(db: AsyncSession, rede: Rede) -> dict[str, Any]:
    lojas = await db.scalars(select(Loja).where(Loja.rede_id == rede.id).order_by(Loja.nome))
    return {"id": str(rede.id), "nome": rede.nome, "lojas": [svc.loja_saida(x) for x in lojas]}


async def _rede(db: AsyncSession, rede_id: uuid.UUID) -> Rede:
    rede = await db.get(Rede, rede_id)
    if rede is None:
        raise ErroApi("nao_encontrado", "Rede não encontrada.", 404)
    return rede


@router_plataforma.get("")
async def listar_redes(
    _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> list[dict[str, Any]]:
    return [await _rede_saida(db, r) for r in await db.scalars(select(Rede).order_by(Rede.nome))]


@router_plataforma.post("", status_code=201)
async def criar_rede(
    entrada: RedeEntrada, _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    rede = Rede(nome=entrada.nome.strip())
    db.add(rede)
    await db.commit()
    return await _rede_saida(db, rede)


@router_plataforma.put("/{rede_id}")
async def renomear_rede(
    rede_id: uuid.UUID,
    entrada: RedeEntrada,
    _: Principal = Depends(superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rede = await _rede(db, rede_id)
    rede.nome = entrada.nome.strip()
    await db.commit()
    return await _rede_saida(db, rede)


@router_plataforma.put("/{rede_id}/lojas")
async def definir_lojas(
    rede_id: uuid.UUID,
    entrada: LojasDaRede,
    _: Principal = Depends(superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """As lojas desta rede (lista completa). Loja que sai fica sem rede."""
    rede = await _rede(db, rede_id)
    ids = set(entrada.lojas)
    lojas = list(await db.scalars(select(Loja).where(Loja.id.in_(ids))))
    if len(lojas) != len(ids):
        raise ErroApi("loja_invalida", "Alguma loja não existe.", 422)
    outra = next((x for x in lojas if x.rede_id not in (None, rede.id)), None)
    if outra is not None:
        raise ErroApi("loja_em_outra_rede", f"{outra.nome} já está em outra rede.", 409)
    for x in await db.scalars(select(Loja).where(Loja.rede_id == rede.id)):
        if x.id not in ids:
            x.rede_id = None
    for x in lojas:
        x.rede_id = rede.id
    await db.commit()
    return await _rede_saida(db, rede)


@router_plataforma.delete("/{rede_id}", status_code=204)
async def apagar_rede(
    rede_id: uuid.UUID, _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> None:
    rede = await _rede(db, rede_id)
    await db.delete(rede)
    await db.commit()
