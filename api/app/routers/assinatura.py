"""Assinatura: tela da loja (Admin › Assinatura) e cobrança na plataforma.

As duas usam a sessão de dono do banco: a configuração de cobrança da
plataforma (com credenciais cifradas) não é visível em sessão de loja. As
rotas da loja filtram sempre pelo `loja_id` do token.
"""

import uuid
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.erros import ErroApi
from app.models import Fatura, Loja
from app.perfis import AREAS
from app.services import assinatura as servico
from app.services.pagamento.base import ErroPsp
from app.services.pagamento.efi import EfiPixProvider
from app.services.pagamento.fake import FakePixProvider
from app.services.pix import NOME_PSP
from app.tenancy import Principal, exigir_perfil

admin = exigir_perfil(*AREAS["admin"])
superadmin = exigir_perfil(*AREAS["plataforma"])

router_loja = APIRouter(prefix="/admin/assinatura", tags=["assinatura"])
router_plataforma = APIRouter(prefix="/plataforma", tags=["plataforma"])

CAMPOS_PSP: dict[str, dict[str, bool]] = {
    "fake": {},
    "efi": {
        "client_id": True,
        "client_secret": True,
        "certificado": True,
        "senha_certificado": True,
        "sandbox": False,
    },
}


# --- Loja ----------------------------------------------------------------------------


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


async def _fatura_da_loja(db: AsyncSession, ator: Principal, fatura_id: uuid.UUID) -> Fatura:
    f = await db.scalar(
        select(Fatura).where(Fatura.id == fatura_id, Fatura.loja_id == ator.loja_id)
    )
    if f is None:
        raise ErroApi("nao_encontrado", "Fatura não encontrada.", 404)
    return f


@router_loja.get("")
async def ver_assinatura(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    cfg = await servico.ler_config(db)
    faturas = await db.scalars(
        select(Fatura)
        .where(Fatura.loja_id == loja.id)
        .order_by(Fatura.competencia.desc())
        .limit(24)
    )
    hoje = servico.hoje_brasil()
    return {
        "plano": loja.plano,
        "valor_mensal": str(servico.preco(cfg, loja.plano)),
        "precos": {p: str(servico.preco(cfg, p)) for p in servico.PLANOS},
        "dia_vencimento": cfg["dia_vencimento"],
        "tolerancia_dias": cfg["tolerancia_dias"],
        "bloqueada": bool(loja.bloqueio),
        "pix_disponivel": servico.pix_ativo(cfg),
        "faturas": [servico.fatura_saida(f, hoje) for f in faturas],
    }


@router_loja.post("/faturas/{fatura_id}/pix")
async def pagar_fatura(
    fatura_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    f = await _fatura_da_loja(db, ator, fatura_id)
    return servico.fatura_saida(await servico.gerar_pix(db, loja, f))


@router_loja.get("/faturas/{fatura_id}")
async def ver_fatura(
    fatura_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    f = await _fatura_da_loja(db, ator, fatura_id)
    return servico.fatura_saida(f)


@router_loja.post("/faturas/{fatura_id}/simular", include_in_schema=False)
async def simular_pagamento(
    fatura_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Só em APP_ENV=dev com o PSP de teste."""
    if not get_settings().is_dev:
        raise ErroApi("nao_encontrado", "Rota não encontrada.", 404)
    f = await _fatura_da_loja(db, ator, fatura_id)
    if f.psp != "fake" or not f.txid:
        raise ErroApi("nao_simulavel", "Esta fatura não usa o PSP de teste.", 409)
    try:
        await FakePixProvider().simular_pagamento(f.txid)
    except ErroPsp as e:
        raise ErroApi("nao_simulavel", str(e), 409) from None
    await servico.processar_txid(db, f.txid)
    await db.refresh(f)
    return servico.fatura_saida(f)


# --- Plataforma: configuração de cobrança --------------------------------------------


def _cobranca_saida(cfg: dict[str, Any]) -> dict[str, Any]:
    p = cfg["pix"]
    try:
        cred = servico.credenciais(cfg)
    except ErroApi:
        cred = {}
    campos = CAMPOS_PSP.get(p["psp"], {})
    return {
        "precos": {k: str(servico.preco(cfg, k)) for k in servico.PLANOS},
        "dia_vencimento": cfg["dia_vencimento"],
        "tolerancia_dias": cfg["tolerancia_dias"],
        "pix": {
            "modo": p["modo"],
            "psp": p["psp"],
            "chave": p.get("chave") or "",
            "nome_recebedor": p.get("nome_recebedor") or "",
            "cidade": p.get("cidade") or "",
            "credenciais": {
                k: (bool(cred.get(k)) if segredo else cred.get(k)) for k, segredo in campos.items()
            },
            "url_webhook": servico.url_webhook(p["psp"]) if p["modo"] == "psp" else None,
            "ativo": servico.pix_ativo(cfg),
        },
        "psps": [{"id": k, "nome": NOME_PSP[k]} for k in CAMPOS_PSP],
    }


class PixPlataforma(BaseModel):
    modo: Literal["desligado", "estatico", "psp"] = "desligado"
    psp: Literal["fake", "efi"] = "efi"
    chave: str = Field(default="", max_length=77)
    nome_recebedor: str = Field(default="", max_length=60)
    cidade: str = Field(default="", max_length=40)
    credenciais: dict[str, Any] = Field(default_factory=dict)

    @field_validator("chave", "nome_recebedor", "cidade")
    @classmethod
    def _limpar(cls, v: str) -> str:
        return v.strip()


class ConfigCobranca(BaseModel):
    precos: dict[Literal["free", "basico", "pro"], Decimal]
    dia_vencimento: int = Field(ge=1, le=28)
    tolerancia_dias: int = Field(ge=0, le=60)
    pix: PixPlataforma

    @field_validator("precos")
    @classmethod
    def _precos(cls, v: dict[str, Decimal]) -> dict[str, Decimal]:
        for valor in v.values():
            if valor < 0 or valor > Decimal("100000"):
                raise ValueError("preço inválido")
        return v


@router_plataforma.get("/cobranca")
async def ver_cobranca(
    _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    return _cobranca_saida(await servico.ler_config(db))


@router_plataforma.put("/cobranca")
async def salvar_cobranca(
    entrada: ConfigCobranca, _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    p = entrada.pix
    if p.modo == "psp" and p.psp == "fake" and get_settings().app_env == "prod":
        raise ErroApi("psp_de_teste", "O PSP de teste não pode ser usado em produção.", 422)
    if p.modo != "desligado" and not p.chave and not (p.modo == "psp" and p.psp == "fake"):
        raise ErroApi("chave_obrigatoria", "Informe a chave Pix da plataforma.", 422)
    atual = await servico.ler_config(db)
    try:
        cred = servico.credenciais(atual) if atual["pix"]["psp"] == p.psp else {}
    except ErroApi:
        cred = {}
    campos = CAMPOS_PSP[p.psp]
    for k, v in p.credenciais.items():
        if k not in campos:
            continue
        if isinstance(v, str):
            if v.strip():
                cred[k] = v.strip()
        elif isinstance(v, bool) and not campos[k]:
            cred[k] = v
    cred["chave"] = p.chave
    cfg = {
        "precos": {k: str(v.quantize(Decimal("0.01"))) for k, v in entrada.precos.items()},
        "dia_vencimento": entrada.dia_vencimento,
        "tolerancia_dias": entrada.tolerancia_dias,
        "pix": p.model_dump(exclude={"credenciais"}),
    }
    cfg = servico.com_credenciais(cfg, cred)
    await servico.gravar_config(db, cfg)
    await db.commit()
    return _cobranca_saida(await servico.ler_config(db))


@router_plataforma.post("/cobranca/testar")
async def testar_cobranca(
    _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Confere as credenciais no PSP. Na Efí, também cadastra a URL do webhook."""
    cfg = await servico.ler_config(db)
    p = cfg["pix"]
    if p["modo"] == "desligado":
        raise ErroApi("pix_desligado", "Ative o Pix antes de testar.", 409)
    if p["modo"] == "estatico":
        return {"ok": True, "mensagem": "Pix estático: a confirmação é feita por você, à mão."}
    prov = servico.provider(cfg)
    try:
        mensagem = await prov.testar()
        if isinstance(prov, EfiPixProvider):
            cred = servico.credenciais(cfg)
            await prov.registrar_webhook(
                f"{servico.url_webhook('efi')}?hmac={cred['webhook_hmac']}&ignorar="
            )
            mensagem += " Webhook cadastrado."
    except ErroPsp as e:
        return {"ok": False, "mensagem": str(e)}
    return {"ok": True, "mensagem": mensagem}


# --- Plataforma: faturas -------------------------------------------------------------


@router_plataforma.get("/faturas")
async def listar_faturas(
    status: Literal["aberta", "paga", "cancelada"] | None = None,
    loja_id: uuid.UUID | None = None,
    _: Principal = Depends(superadmin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    q = select(Fatura, Loja.nome, Loja.slug, Loja.bloqueio).join(Loja, Loja.id == Fatura.loja_id)
    if status:
        q = q.where(Fatura.status == status)
    if loja_id:
        q = q.where(Fatura.loja_id == loja_id)
    q = q.order_by(Fatura.competencia.desc(), Loja.nome).limit(500)
    hoje = servico.hoje_brasil()
    return [
        {
            **servico.fatura_saida(f, hoje),
            "loja_nome": nome,
            "loja_slug": slug,
            "loja_bloqueada": bool(bloqueio),
        }
        for f, nome, slug, bloqueio in (await db.execute(q)).all()
    ]


async def _fatura(db: AsyncSession, fatura_id: uuid.UUID) -> Fatura:
    f = await db.scalar(select(Fatura).where(Fatura.id == fatura_id).with_for_update())
    if f is None:
        raise ErroApi("nao_encontrado", "Fatura não encontrada.", 404)
    return f


@router_plataforma.post("/faturas/{fatura_id}/pagar")
async def marcar_paga(
    fatura_id: uuid.UUID, ator: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Confirmação manual (Pix estático, transferência ou dinheiro)."""
    f = await _fatura(db, fatura_id)
    await servico.confirmar_fatura(db, f, manual_por=ator.usuario_id)
    await db.refresh(f)
    return servico.fatura_saida(f)


@router_plataforma.post("/faturas/{fatura_id}/cancelar")
async def cancelar_fatura(
    fatura_id: uuid.UUID, _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Perdoa a fatura (ex.: cortesia). Libera a loja se nada mais atrasa."""
    f = await _fatura(db, fatura_id)
    if f.status != "aberta":
        raise ErroApi("fatura_fechada", "Esta fatura não está em aberto.", 409)
    f.status = "cancelada"
    f.copia_cola = None
    f.qr_base64 = None
    loja = await db.get(Loja, f.loja_id)
    await db.flush()
    if loja is not None:
        await servico.atualizar_bloqueio(db, loja, await servico.ler_config(db))
    await db.commit()
    await db.refresh(f)
    return servico.fatura_saida(f)


@router_plataforma.post("/faturas/gerar")
async def gerar_agora(
    _: Principal = Depends(superadmin), db: AsyncSession = Depends(get_db)
) -> dict[str, int]:
    """Roda já o que o worker faz todo dia: faturas do mês e bloqueios."""
    return await servico.cobrar(db)
