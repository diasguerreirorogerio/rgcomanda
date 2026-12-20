"""Vale-presente.

- Cliente (sem login): `/publico/lojas/{slug}/vales` (comprar pelo link
  `/v/<slug>`) e `/publico/vales/{token}` (acompanhar o Pix e ver o vale pago).
- Caixa: `/caixa/vales/{codigo}` consulta o saldo e
  `/caixa/sessoes/{id}/vale` paga a conta com o vale.
- Admin: `/admin/vales` (lista, venda no balcão, confirmar Pix estático,
  cancelar) e `/admin/vales/config`.
"""

import uuid
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.erros import ErroApi
from app.models import Loja, MovimentoVale, ValePresente
from app.perfis import AREAS
from app.ratelimit import limitar
from app.redis import get_redis
from app.schemas.comum import Dinheiro
from app.services import vales
from app.services.pagamento.base import ErroPsp
from app.services.pagamento.fake import FakePixProvider
from app.tenancy import Principal, ativar_loja, db_loja, exigir_perfil

router_publico = APIRouter(prefix="/publico", tags=["público: vale-presente"])
router_caixa = APIRouter(prefix="/caixa", tags=["caixa: vale-presente"])
router_admin = APIRouter(prefix="/admin/vales", tags=["admin: vale-presente"])
caixa_perfil = exigir_perfil(*AREAS["caixa"])
admin = exigir_perfil(*AREAS["admin"])


def _ip(request: Request) -> str:
    return request.client.host if request.client else "desconhecido"


def _link(token: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/vale/{token}"


async def _loja_por_slug(db: AsyncSession, slug: str) -> Loja:
    loja = await db.scalar(select(Loja).where(Loja.slug == slug.lower(), Loja.ativo.is_(True)))
    if loja is None:
        raise ErroApi("loja_nao_encontrada", "Loja não encontrada.", 404)
    await ativar_loja(db, loja.id)
    return loja


async def _loja(db: AsyncSession, ator: Principal, travar: bool = False) -> Loja:
    q = select(Loja).where(Loja.id == ator.loja_id)
    loja = await db.scalar(q.with_for_update() if travar else q)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


# --- Cliente ----------------------------------------------------------------------------


class CompraVale(BaseModel):
    valor: Dinheiro
    comprador_nome: str = Field(min_length=2, max_length=60)
    comprador_telefone: str = Field(min_length=10, max_length=20)
    presenteado_nome: str | None = Field(default=None, max_length=60)
    mensagem: str | None = Field(default=None, max_length=200)


@router_publico.get("/lojas/{slug}/vales")
async def ver_vales_da_loja(slug: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    loja = await _loja_por_slug(db, slug)
    dados = vales.publico(loja)
    if not dados["ativo"]:
        raise ErroApi("vales_desligados", "Esta loja não vende vale-presente pelo link.", 404)
    return dados


def _minha(v: ValePresente, loja: Loja) -> dict[str, Any]:
    simulavel = get_settings().is_dev and v.psp == "fake" and v.status == "pendente"
    return {
        **vales.saida(v, completo=False),
        "simulavel": simulavel,
        "loja": {"nome": loja.nome, "slug": loja.slug, "cor_primaria": loja.cor_primaria},
    }


@router_publico.post("/lojas/{slug}/vales", status_code=201)
async def comprar(
    slug: str, entrada: CompraVale, request: Request, db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    loja = await _loja_por_slug(db, slug)
    await limitar(f"vale:ip:{_ip(request)}", 5)
    await limitar(f"vale:loja:{loja.id}", 60)
    v = await vales.comprar_online(
        db,
        loja,
        valor=entrada.valor,
        comprador_nome=entrada.comprador_nome,
        comprador_telefone=entrada.comprador_telefone,
        presenteado_nome=entrada.presenteado_nome,
        mensagem=entrada.mensagem,
    )
    await db.commit()
    return {**_minha(v, loja), "token": v.token, "link": _link(v.token)}


async def _do_token(db: AsyncSession, token: str) -> tuple[ValePresente, Loja]:
    v, loja = await vales.por_token(db, token)
    await ativar_loja(db, loja.id)
    v = await db.scalar(select(ValePresente).where(ValePresente.id == v.id))
    return v, loja


@router_publico.get("/vales/{token}")
async def ver_meu_vale(token: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    v, loja = await _do_token(db, token)
    # Pix com PSP ainda pendente: consulta o PSP no máximo a cada 10 s por vale.
    if v.status == "pendente" and v.psp not in (None, "estatico") and v.txid:
        if await get_redis().set(f"rgcomanda:vale:consulta:{v.id}", "1", ex=10, nx=True):
            await vales.processar_txid(db, loja, v.txid)
            v = await db.scalar(select(ValePresente).where(ValePresente.id == v.id))
    return _minha(v, loja)


@router_publico.post("/vales/{token}/simular")
async def simular(token: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Só em APP_ENV=dev: paga o Pix do vale no PSP de teste (a confirmação segue o
    caminho real, pela consulta ao PSP)."""
    if not get_settings().is_dev:
        raise ErroApi("nao_encontrado", "Rota não encontrada.", 404)
    v, loja = await _do_token(db, token)
    if v.psp != "fake" or not v.txid:
        raise ErroApi("nao_simulavel", "Só o PSP de teste simula pagamento.", 409)
    try:
        await FakePixProvider({}).simular_pagamento(v.txid)
    except ErroPsp as e:
        raise ErroApi("nao_simulavel", str(e), 409) from None
    await vales.processar_txid(db, loja, v.txid)
    v = await db.scalar(select(ValePresente).where(ValePresente.id == v.id))
    return _minha(v, loja)


# --- Caixa ------------------------------------------------------------------------------


class UsoVale(BaseModel):
    codigo: str = Field(min_length=12, max_length=20)
    valor: Dinheiro | None = None


@router_caixa.get("/vales/{codigo}")
async def consultar_vale(
    codigo: str, ator: Principal = Depends(caixa_perfil), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    await limitar(f"vale:consulta:{ator.usuario_id}", 30)
    loja = await _loja(db, ator)
    v = await vales.por_codigo(db, loja, codigo)
    return {
        **vales.saida(v, completo=False),
        "usavel": v.status == "ativo" and v.saldo > 0 and v.validade >= vales.hoje(loja),
    }


@router_caixa.post("/sessoes/{sessao_id}/vale", status_code=201)
async def pagar_com_vale(
    sessao_id: uuid.UUID,
    entrada: UsoVale,
    ator: Principal = Depends(caixa_perfil),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    await limitar(f"vale:uso:{ator.usuario_id}", 20)
    loja = await _loja(db, ator)
    pag = await vales.usar(
        db,
        loja=loja,
        sessao_id=sessao_id,
        codigo=entrada.codigo,
        valor=entrada.valor,
        usuario_id=ator.usuario_id,
    )
    v = await vales.por_codigo(db, loja, entrada.codigo)
    return {
        "pagamento_id": str(pag.id),
        "valor": str(pag.valor),
        "saldo_restante": str(v.saldo),
    }


# --- Admin ------------------------------------------------------------------------------


class VendaBalcao(BaseModel):
    valor: Dinheiro
    forma_pagamento: Literal["dinheiro", "pix_balcao", "credito", "debito", "outro"]
    comprador_nome: str = Field(min_length=2, max_length=60)
    comprador_telefone: str | None = Field(default=None, max_length=20)
    presenteado_nome: str | None = Field(default=None, max_length=60)
    mensagem: str | None = Field(default=None, max_length=200)


class Cancelamento(BaseModel):
    motivo: str = Field(min_length=3, max_length=200)


class ConfigVales(BaseModel):
    ativo: bool
    valores: list[Dinheiro] = Field(default_factory=list, max_length=8)
    valor_min: Dinheiro = Decimal("20.00")
    valor_max: Dinheiro = Decimal("1000.00")
    validade_meses: int = Field(default=12, ge=1, le=60)


def _config_saida(loja: Loja) -> dict[str, Any]:
    c = vales.config_vales(loja)
    return {
        "ativo": bool(c["ativo"]),
        "valores": [str(v) for v in c["valores"]],
        "valor_min": str(c["valor_min"]),
        "valor_max": str(c["valor_max"]),
        "validade_meses": c["validade_meses"],
        "pix_ativo": vales.pix.pix_ativo(loja),
        "link": f"{get_settings().public_base_url.rstrip('/')}/v/{loja.slug}",
    }


@router_admin.get("/config")
async def ver_config(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _config_saida(await _loja(db, ator))


@router_admin.put("/config")
async def salvar_config(
    entrada: ConfigVales, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    if entrada.valor_min > entrada.valor_max:
        raise ErroApi("faixa_invalida", "O valor mínimo passa do máximo.", 422)
    if any(v < entrada.valor_min or v > entrada.valor_max for v in entrada.valores):
        raise ErroApi("faixa_invalida", "Os valores sugeridos precisam caber na faixa.", 422)
    loja = await _loja(db, ator, travar=True)
    loja.config = {
        **(loja.config or {}),
        "vales": {
            "ativo": entrada.ativo,
            "valores": [str(v) for v in sorted(set(entrada.valores))],
            "valor_min": str(entrada.valor_min),
            "valor_max": str(entrada.valor_max),
            "validade_meses": entrada.validade_meses,
        },
    }
    await db.commit()
    return _config_saida(loja)


@router_admin.get("")
async def listar(
    status: Literal["pendente", "ativo", "cancelado", "expirado"] | None = None,
    limite: int = Query(default=100, ge=1, le=500),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> list[dict[str, Any]]:
    q = select(ValePresente).where(ValePresente.loja_id == ator.loja_id)
    if status:
        q = q.where(ValePresente.status == status)
    lista = await db.scalars(q.order_by(ValePresente.criado_em.desc()).limit(limite))
    return [vales.saida(v) for v in lista]


@router_admin.post("", status_code=201)
async def vender(
    entrada: VendaBalcao, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    v = await vales.vender_no_balcao(
        db,
        loja,
        usuario_id=ator.usuario_id,
        **entrada.model_dump(),
    )
    await db.commit()
    return {**vales.saida(v), "link": _link(v.token)}


async def _vale(db: AsyncSession, loja_id: uuid.UUID, vale_id: uuid.UUID) -> ValePresente:
    v = await db.scalar(
        select(ValePresente)
        .where(ValePresente.loja_id == loja_id, ValePresente.id == vale_id)
        .with_for_update()
    )
    if v is None:
        raise ErroApi("nao_encontrado", "Vale não encontrado.", 404)
    return v


@router_admin.get("/{vale_id}/movimentos")
async def movimentos(
    vale_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    linhas = await db.scalars(
        select(MovimentoVale)
        .where(MovimentoVale.loja_id == ator.loja_id, MovimentoVale.vale_id == vale_id)
        .order_by(MovimentoVale.criado_em)
    )
    return [
        {
            "tipo": m.tipo,
            "valor": str(m.valor),
            "saldo_apos": str(m.saldo_apos),
            "pagamento_id": str(m.pagamento_id) if m.pagamento_id else None,
            "criado_em": m.criado_em.isoformat(),
        }
        for m in linhas
    ]


@router_admin.post("/{vale_id}/confirmar")
async def confirmar(
    vale_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Pix estático: a loja viu o dinheiro na conta e ativa o vale."""
    loja = await _loja(db, ator)
    v = await _vale(db, loja.id, vale_id)
    if v.status != "pendente":
        raise ErroApi("vale_ja_pago", "Este vale não está esperando pagamento.", 409)
    await vales.confirmar_pagamento(db, loja, v, usuario_id=ator.usuario_id)
    await db.commit()
    return vales.saida(v)


@router_admin.post("/{vale_id}/cancelar")
async def cancelar(
    vale_id: uuid.UUID,
    entrada: Cancelamento,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    v = await _vale(db, loja.id, vale_id)
    await vales.cancelar(db, loja, v, motivo=entrada.motivo.strip(), usuario_id=ator.usuario_id)
    await db.commit()
    return vales.saida(v)
