"""Admin: integrações da loja (maquininha TEF, painel de senhas, WhatsApp e iFood).

Segredos (tokens e chaves) nunca voltam na resposta: só se estão definidos.
"""

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import Loja
from app.perfis import AREAS
from app.services import senhas, tef
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin", tags=["admin: integrações"])

admin = exigir_perfil(*AREAS["admin"])


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.scalar(select(Loja).where(Loja.id == ator.loja_id).with_for_update())
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


def _gravar(loja: Loja, chave: str, dados: dict[str, Any]) -> None:
    loja.config = {**(loja.config or {}), chave: dados}


# --- TEF ------------------------------------------------------------------------------


class ConfigTef(BaseModel):
    modo: Literal["desligado", "fake", "agente"]
    parcelas_max: int = Field(default=12, ge=1, le=12)


def _tef_saida(loja: Loja, token: str | None = None) -> dict[str, Any]:
    cfg = tef.config_tef(loja)
    corpo = {
        "modo": cfg["modo"],
        "parcelas_max": cfg["parcelas_max"],
        "token_definido": bool(cfg.get("token_hash")),
    }
    if token:
        corpo["token"] = token  # só ao gerar
    return corpo


@router.get("/tef")
async def ver_tef(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _tef_saida(await _loja(db, ator))


@router.put("/tef")
async def salvar_tef(
    entrada: ConfigTef, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    if entrada.modo == "fake" and get_settings().app_env == "prod":
        raise ErroApi("tef_de_teste", "A maquininha de teste não pode ser usada em produção.", 422)
    loja = await _loja(db, ator)
    atual = tef.config_tef(loja)
    _gravar(loja, "tef", {**entrada.model_dump(), "token_hash": atual.get("token_hash")})
    await db.commit()
    return _tef_saida(loja)


@router.post("/tef/token")
async def gerar_token_tef(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Token do agente TEF. Gerar outro derruba o anterior na hora."""
    loja = await _loja(db, ator)
    token = tef.novo_token()
    _gravar(loja, "tef", {**tef.config_tef(loja), "token_hash": tef.hash_token(token)})
    await db.commit()
    return _tef_saida(loja, token)


# --- Painel de senhas ---------------------------------------------------------------


class ConfigSenhas(BaseModel):
    ativo: bool
    tipos: list[Literal["balcao", "totem", "online", "ifood", "mesa"]] = Field(
        default_factory=lambda: ["balcao", "totem", "online"], min_length=1, max_length=5
    )
    mostrar_nome: bool = False
    pronto_min: int = Field(default=20, ge=1, le=240)
    falar: bool = True


def _senhas_saida(loja: Loja) -> dict[str, Any]:
    cfg = senhas.config_senhas(loja)
    return {
        **{k: cfg[k] for k in ConfigSenhas.model_fields},
        "link": senhas.link(cfg.get("token")) if cfg["ativo"] else None,
    }


@router.get("/senhas")
async def ver_senhas(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _senhas_saida(await _loja(db, ator))


@router.put("/senhas")
async def salvar_senhas(
    entrada: ConfigSenhas, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    token = senhas.config_senhas(loja).get("token") or senhas.novo_token()
    dados = entrada.model_dump()
    dados["tipos"] = sorted(set(dados["tipos"]))
    _gravar(loja, "senhas", {**dados, "token": token})
    await db.commit()
    return _senhas_saida(loja)


@router.post("/senhas/link")
async def novo_link_senhas(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Troca o link da TV (o anterior para de funcionar)."""
    loja = await _loja(db, ator)
    _gravar(loja, "senhas", {**senhas.config_senhas(loja), "token": senhas.novo_token()})
    await db.commit()
    return _senhas_saida(loja)
