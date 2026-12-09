"""Plataforma (superadmin): lojas, planos, uso e onboarding.

Sessão de sistema (sem RLS de loja): só o superadmin chega aqui.
"""

import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.erros import ErroApi
from app.models import Loja, Pedido, PontoAtendimento, Usuario
from app.models.loja import CONFIG_PADRAO
from app.perfis import AREAS
from app.schemas.usuario import normalizar_email
from app.security import hash_senha
from app.services.cardapio import invalidar_cache
from app.services.cardapio_exemplo import criar_cardapio_exemplo
from app.services.qrcodes import gerar_qr_token
from app.tenancy import Principal, exigir_perfil

router = APIRouter(prefix="/plataforma", tags=["plataforma"])

superadmin = exigir_perfil(*AREAS["plataforma"])

Plano = Literal["free", "basico", "pro"]
_SLUG = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,58}[a-z0-9])?$")
_COR = re.compile(r"^#[0-9a-fA-F]{6}$")
RESERVADOS = {"admin", "api", "plataforma", "www", "app", "painel", "caixa", "atendente"}


def _inicio_mes(agora: datetime, meses_atras: int = 0) -> datetime:
    ano, mes = agora.year, agora.month - meses_atras
    while mes <= 0:
        mes += 12
        ano -= 1
    return datetime(ano, mes, 1, tzinfo=UTC)


async def _uso(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    """Pedidos no mês atual e no anterior (UTC), usuários ativos e pontos."""
    if not ids:
        return {}
    agora = datetime.now(UTC)
    mes, anterior = _inicio_mes(agora), _inicio_mes(agora, 1)
    uso: dict[uuid.UUID, dict[str, int]] = {
        i: {"pedidos_mes": 0, "pedidos_mes_anterior": 0, "usuarios": 0, "pontos": 0} for i in ids
    }
    linhas = await db.execute(
        select(
            Pedido.loja_id,
            func.count().filter(Pedido.criado_em >= mes),
            func.count().filter(Pedido.criado_em < mes),
        )
        .where(Pedido.loja_id.in_(ids), Pedido.criado_em >= anterior)
        .group_by(Pedido.loja_id)
    )
    for loja_id, atual, ant in linhas:
        uso[loja_id].update(pedidos_mes=atual, pedidos_mes_anterior=ant)
    for modelo, chave, filtro in (
        (Usuario, "usuarios", Usuario.ativo.is_(True)),
        (PontoAtendimento, "pontos", PontoAtendimento.ativo.is_(True)),
    ):
        for loja_id, n in await db.execute(
            select(modelo.loja_id, func.count())
            .where(modelo.loja_id.in_(ids), filtro)
            .group_by(modelo.loja_id)
        ):
            uso[loja_id][chave] = n
    return uso


async def _saida(db: AsyncSession, loja: Loja, uso: dict | None = None) -> dict[str, Any]:
    if uso is None:
        uso = (await _uso(db, [loja.id]))[loja.id]
    dono = await db.scalar(
        select(Usuario)
        .where(Usuario.loja_id == loja.id, Usuario.perfil == "dono")
        .order_by(Usuario.criado_em)
        .limit(1)
    )
    return {
        "id": str(loja.id),
        "nome": loja.nome,
        "slug": loja.slug,
        "cnpj": loja.cnpj,
        "telefone": loja.telefone,
        "endereco": loja.endereco,
        "cor_primaria": loja.cor_primaria,
        "plano": loja.plano,
        "ativo": loja.ativo,
        "criado_em": loja.criado_em.isoformat(),
        "dono": {"nome": dono.nome, "email": dono.email} if dono else None,
        "uso": uso,
    }


@router.get("/lojas")
async def listar(
    _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> list[dict[str, Any]]:
    lojas = list(await db.scalars(select(Loja).order_by(Loja.nome)))
    uso = await _uso(db, [loja.id for loja in lojas])
    return [await _saida(db, loja, uso[loja.id]) for loja in lojas]


@router.get("/lojas/{loja_id}")
async def detalhar(
    loja_id: uuid.UUID, _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    return await _saida(db, await _obter(db, loja_id))


async def _obter(db: AsyncSession, loja_id: uuid.UUID) -> Loja:
    loja = await db.get(Loja, loja_id)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


class DadosLoja(BaseModel):
    nome: str = Field(min_length=2, max_length=120)
    cnpj: str | None = Field(default=None, max_length=18)
    telefone: str | None = Field(default=None, max_length=20)
    endereco: str | None = Field(default=None, max_length=255)
    cor_primaria: str = "#C2410C"
    plano: Plano = "free"

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        return v.strip()

    @field_validator("cor_primaria")
    @classmethod
    def _cor(cls, v: str) -> str:
        if not _COR.match(v):
            raise ValueError("use uma cor no formato #RRGGBB")
        return v.upper()


class NovaLoja(DadosLoja):
    slug: str = Field(min_length=2, max_length=60)
    dono_nome: str = Field(min_length=2, max_length=120)
    dono_email: str = Field(max_length=254)
    dono_senha: str = Field(min_length=8, max_length=128)
    cardapio_exemplo: bool = True

    _email = field_validator("dono_email")(normalizar_email)
    mesas: int = Field(default=10, ge=0, le=200)
    balcao: bool = True

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        v = v.strip().lower()
        if not _SLUG.match(v):
            raise ValueError("use só letras minúsculas, números e hífen")
        if v in RESERVADOS:
            raise ValueError("este endereço é reservado")
        return v


@router.post("/lojas", status_code=201)
async def criar(
    dados: NovaLoja, _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Onboarding: loja + usuário dono + mesas/balcão + cardápio de exemplo."""
    loja = Loja(
        **dados.model_dump(include=set(DadosLoja.model_fields)),
        slug=dados.slug,
        config=dict(CONFIG_PADRAO),
    )
    db.add(loja)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ErroApi("slug_em_uso", "Já existe uma loja com este endereço.", 409) from None
    db.add(
        Usuario(
            loja_id=loja.id,
            nome=dados.dono_nome.strip(),
            email=dados.dono_email,
            senha_hash=hash_senha(dados.dono_senha),
            perfil="dono",
        )
    )
    pontos = [("mesa", f"Mesa {n:02d}") for n in range(1, dados.mesas + 1)]
    if dados.balcao:
        pontos.append(("balcao", "Balcão"))
    db.add_all(
        PontoAtendimento(loja_id=loja.id, tipo=t, identificador=i, qr_token=gerar_qr_token())
        for t, i in pontos
    )
    if dados.cardapio_exemplo:
        await criar_cardapio_exemplo(db, loja.id)
    await db.commit()
    await invalidar_cache(loja.id)
    await db.refresh(loja)
    return await _saida(db, loja)


class AtualizarLoja(BaseModel):
    nome: str | None = Field(default=None, min_length=2, max_length=120)
    cnpj: str | None = Field(default=None, max_length=18)
    telefone: str | None = Field(default=None, max_length=20)
    endereco: str | None = Field(default=None, max_length=255)
    plano: Plano | None = None
    ativo: bool | None = None


@router.patch("/lojas/{loja_id}")
async def atualizar(
    loja_id: uuid.UUID,
    dados: AtualizarLoja,
    _: Principal = Depends(superadmin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Editar, mudar plano, suspender (`ativo: false`) ou reativar. Loja suspensa:
    ninguém dela entra, e os QR Codes mostram "QR não ativo"."""
    loja = await _obter(db, loja_id)
    for campo, valor in dados.model_dump(exclude_unset=True).items():
        if isinstance(valor, str):
            valor = valor.strip() or None
        if campo in ("nome", "plano", "ativo") and valor is None:
            continue
        setattr(loja, campo, valor)
    await db.commit()
    await db.refresh(loja)
    await invalidar_cache(loja.id)
    return await _saida(db, loja)
