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
from app.models import Loja, MensagemWhatsapp
from app.perfis import AREAS
from app.services import senhas, tef, whatsapp
from app.services.cifra import cifrar
from app.services.mensageria.whatsapp import ErroEnvio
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


# --- WhatsApp ----------------------------------------------------------------------


class ConfigWhatsapp(BaseModel):
    provedor: Literal["desligado", "fake", "evolution"]
    url: str = Field(default="", max_length=300)
    instancia: str = Field(default="", max_length=80)
    apikey: str = Field(default="", max_length=300)  # vazio mantém a gravada
    avisar_pronto: bool = True
    texto_retirada: str = Field(default=whatsapp.TEXTO_RETIRADA, min_length=5, max_length=500)
    texto_entrega: str = Field(default=whatsapp.TEXTO_ENTREGA, min_length=5, max_length=500)


def _whatsapp_saida(loja: Loja) -> dict[str, Any]:
    cfg = whatsapp.config_whatsapp(loja)
    return {
        **{k: cfg[k] for k in ConfigWhatsapp.model_fields if k != "apikey"},
        "apikey_definida": bool(cfg.get("apikey")),
    }


@router.get("/whatsapp")
async def ver_whatsapp(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _whatsapp_saida(await _loja(db, ator))


@router.put("/whatsapp")
async def salvar_whatsapp(
    entrada: ConfigWhatsapp, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    atual = whatsapp.config_whatsapp(loja)
    dados = entrada.model_dump(exclude={"apikey"})
    dados["url"] = dados["url"].strip()
    dados["instancia"] = dados["instancia"].strip()
    apikey = entrada.apikey.strip()
    dados["apikey"] = cifrar({"apikey": apikey}) if apikey else atual.get("apikey", "")
    if entrada.provedor == "evolution" and not (
        dados["url"] and dados["instancia"] and dados["apikey"]
    ):
        raise ErroApi(
            "config_incompleta", "Informe o endereço, a instância e a chave da Evolution API.", 422
        )
    _gravar(loja, "whatsapp", dados)
    await db.commit()
    return _whatsapp_saida(loja)


class Teste(BaseModel):
    telefone: str = Field(min_length=10, max_length=20)


@router.post("/whatsapp/testar")
async def testar_whatsapp(
    entrada: Teste, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Manda uma mensagem de teste para o número informado."""
    loja = await _loja(db, ator)
    if not whatsapp.ativo(loja):
        raise ErroApi("whatsapp_desligado", "Ligue o WhatsApp antes de testar.", 409)
    numero = whatsapp.numero_whatsapp(entrada.telefone)
    try:
        await whatsapp.enviador(loja).enviar(numero, f"Teste do {loja.nome}: o aviso está ligado.")
    except ErroEnvio as e:
        return {"ok": False, "mensagem": str(e)}
    return {"ok": True, "mensagem": f"Mensagem enviada para {numero}."}


@router.get("/whatsapp/mensagens")
async def mensagens_whatsapp(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    msgs = await db.scalars(
        select(MensagemWhatsapp)
        .where(MensagemWhatsapp.loja_id == ator.loja_id)
        .order_by(MensagemWhatsapp.criado_em.desc())
        .limit(50)
    )
    return [whatsapp.mensagem_saida(m) for m in msgs]
