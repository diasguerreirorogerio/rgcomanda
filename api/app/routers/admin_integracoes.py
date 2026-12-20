"""Admin: integrações da loja (maquininha TEF, painel de senhas, WhatsApp, iFood,
Telegram e os apps de delivery Rappi, 99Food e aiqfome).

Segredos (tokens e chaves) nunca voltam na resposta: só se estão definidos.
"""

import secrets
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import Loja, MensagemWhatsapp, Produto
from app.perfis import AREAS
from app.services import delivery_apps, ifood, senhas, tef, telegram, whatsapp
from app.services.cifra import cifrar
from app.services.mensageria.delivery import fake_novo_pedido as fake_delivery
from app.services.mensageria.ifood import fake_novo_pedido
from app.services.mensageria.telegram import ErroTelegram, fake_mensagem, fake_respostas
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


# --- iFood -----------------------------------------------------------------------------


class ConfigIfood(BaseModel):
    provedor: Literal["desligado", "fake", "api"]
    merchant_id: str = Field(default="", max_length=60)
    client_id: str = Field(default="", max_length=120)
    client_secret: str = Field(default="", max_length=300)  # vazio mantém o gravado
    confirmar_auto: bool = True


def _ifood_saida(loja: Loja) -> dict[str, Any]:
    cfg = ifood.config_ifood(loja)
    s = get_settings()
    return {
        **{k: cfg[k] for k in ConfigIfood.model_fields if k != "client_secret"},
        "client_secret_definido": bool(cfg.get("client_secret") or s.ifood_client_secret),
        "credenciais_da_plataforma": bool(s.ifood_client_id and s.ifood_client_secret),
    }


@router.get("/ifood")
async def ver_ifood(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _ifood_saida(await _loja(db, ator))


@router.put("/ifood")
async def salvar_ifood(
    entrada: ConfigIfood, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    atual = ifood.config_ifood(loja)
    s = get_settings()
    dados = entrada.model_dump(exclude={"client_secret"})
    dados["merchant_id"] = dados["merchant_id"].strip()
    dados["client_id"] = dados["client_id"].strip()
    segredo = entrada.client_secret.strip()
    dados["client_secret"] = (
        cifrar({"segredo": segredo}) if segredo else atual.get("client_secret", "")
    )
    if entrada.provedor == "api":
        tem_app = (dados["client_id"] and dados["client_secret"]) or (
            s.ifood_client_id and s.ifood_client_secret
        )
        if not dados["merchant_id"] or not tem_app:
            raise ErroApi(
                "config_incompleta",
                "Informe o código da loja no iFood e as credenciais do aplicativo.",
                422,
            )
    if entrada.provedor != "desligado":
        await ifood.garantir_ponto(db, loja)
    _gravar(loja, "ifood", dados)
    await db.commit()
    return _ifood_saida(loja)


@router.get("/ifood/pedidos")
async def pedidos_ifood(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    return await ifood.recentes(db, ator.loja_id)  # type: ignore[arg-type]


class SimularIfood(BaseModel):
    modalidade: Literal["entrega", "retirada"] = "entrega"


@router.post("/ifood/simular", status_code=201)
async def simular_ifood(
    entrada: SimularIfood, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Só no modo de teste: põe um pedido no iFood de mentira com dois produtos
    do cardápio. Ele chega na cozinha na próxima rodada do worker (até 30 s)."""
    loja = await _loja(db, ator)
    if ifood.config_ifood(loja)["provedor"] != "fake":
        raise ErroApi("ifood_nao_teste", "Simular só funciona no modo de teste.", 409)
    produtos = list(
        await db.scalars(
            select(Produto)
            .where(Produto.loja_id == loja.id, Produto.disponivel.is_(True))
            .order_by(Produto.ordem, Produto.nome)
            .limit(2)
        )
    )
    if not produtos:
        raise ErroApi("cardapio_vazio", "Cadastre produtos antes de simular.", 409)
    itens = [
        {
            "name": p.nome,
            "externalCode": p.codigo or "",
            "quantity": 1,
            "unitPrice": float(p.preco),
            "totalPrice": float(p.preco),
        }
        for p in produtos
    ]
    sub = sum(Decimal(str(i["totalPrice"])) for i in itens)
    taxa = Decimal("5.00") if entrada.modalidade == "entrega" else Decimal("0.00")
    dados = {
        "displayId": f"{secrets.randbelow(9000) + 1000}",
        "orderType": "DELIVERY" if entrada.modalidade == "entrega" else "TAKEOUT",
        "customer": {"name": "Cliente Teste iFood", "phone": {"localizer": "12345678"}},
        "items": itens,
        "total": {
            "subTotal": float(sub),
            "deliveryFee": float(taxa),
            "benefits": 0,
            "orderAmount": float(sub + taxa),
        },
        "delivery": {
            "deliveryAddress": {
                "formattedAddress": "Rua de Teste, 100",
                "neighborhood": "Centro",
            }
        },
    }
    order_id = await fake_novo_pedido(loja.id, dados)
    return {"ifood_id": order_id, "codigo": dados["displayId"]}


# --- Telegram (consulta do dono) ------------------------------------------------------


class ConfigTelegram(BaseModel):
    provedor: Literal["desligado", "fake", "api"]
    token: str = Field(default="", max_length=200)  # vazio mantém o gravado
    autorizados: list[int] = Field(default_factory=list, max_length=20)
    avisar_validade: bool = True


def _telegram_saida(loja: Loja) -> dict[str, Any]:
    cfg = telegram.config_telegram(loja)
    return {
        "provedor": cfg["provedor"],
        "autorizados": [int(x) for x in cfg["autorizados"]],
        "avisar_validade": bool(cfg["avisar_validade"]),
        "token_definido": bool(cfg.get("token")),
    }


@router.get("/telegram")
async def ver_telegram(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _telegram_saida(await _loja(db, ator))


@router.put("/telegram")
async def salvar_telegram(
    entrada: ConfigTelegram, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    atual = telegram.config_telegram(loja)
    token = entrada.token.strip()
    dados = {
        "provedor": entrada.provedor,
        "token": cifrar({"token": token}) if token else atual.get("token", ""),
        "autorizados": sorted(set(entrada.autorizados)),
        "avisar_validade": entrada.avisar_validade,
    }
    if entrada.provedor == "api" and not dados["token"]:
        raise ErroApi("config_incompleta", "Informe o token do bot do Telegram.", 422)
    _gravar(loja, "telegram", dados)
    await db.commit()
    return _telegram_saida(loja)


@router.post("/telegram/testar")
async def testar_telegram(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Confere o token (getMe) e diz o nome do bot."""
    loja = await _loja(db, ator)
    if not telegram.ativo(loja):
        raise ErroApi("telegram_desligado", "Ligue o Telegram antes de testar.", 409)
    try:
        nome = await telegram.bot(loja).quem_sou()
    except ErroTelegram as e:
        return {"ok": False, "mensagem": str(e)}
    return {"ok": True, "mensagem": f"Bot @{nome} pronto. Mande /id para ele no Telegram."}


class SimularTelegram(BaseModel):
    chat_id: int
    texto: str = Field(min_length=1, max_length=200)


@router.post("/telegram/simular")
async def simular_telegram(
    entrada: SimularTelegram, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Só no modo de teste: manda uma mensagem ao bot e devolve a resposta dele."""
    loja = await _loja(db, ator)
    if telegram.config_telegram(loja)["provedor"] != "fake":
        raise ErroApi("telegram_nao_teste", "Simular só funciona no modo de teste.", 409)
    await db.commit()
    await fake_mensagem(loja.id, entrada.chat_id, entrada.texto)
    await telegram.processar(db, loja)
    respostas = await fake_respostas(loja.id)
    return {"resposta": respostas[-1]["texto"] if respostas else None}


# --- Rappi, 99Food e aiqfome -------------------------------------------------------------


class ConfigDelivery(BaseModel):
    provedor: Literal["desligado", "fake", "api"]
    loja_externa: str = Field(default="", max_length=80)
    client_id: str = Field(default="", max_length=120)
    client_secret: str = Field(default="", max_length=300)  # vazio mantém o gravado
    confirmar_auto: bool = True


def _delivery_saida(loja: Loja, app: str) -> dict[str, Any]:
    cfg = delivery_apps.config_app(loja, app)
    return {
        "app": app,
        "nome": delivery_apps.APPS[app],
        **{k: cfg[k] for k in ConfigDelivery.model_fields if k != "client_secret"},
        "client_secret_definido": bool(cfg.get("client_secret")),
    }


@router.get("/delivery")
async def ver_delivery(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    loja = await _loja(db, ator)
    return [_delivery_saida(loja, app) for app in delivery_apps.APPS]


@router.put("/delivery/{app}")
async def salvar_delivery(
    app: str,
    entrada: ConfigDelivery,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    atual = delivery_apps.config_app(loja, app)
    dados = entrada.model_dump(exclude={"client_secret"})
    dados["loja_externa"] = dados["loja_externa"].strip()
    dados["client_id"] = dados["client_id"].strip()
    segredo = entrada.client_secret.strip()
    dados["client_secret"] = (
        cifrar({"segredo": segredo}) if segredo else atual.get("client_secret", "")
    )
    if entrada.provedor == "api" and not (
        dados["loja_externa"] and dados["client_id"] and dados["client_secret"]
    ):
        raise ErroApi(
            "config_incompleta",
            "Informe o código da loja no app e as credenciais de parceiro.",
            422,
        )
    if entrada.provedor != "desligado":
        await delivery_apps.garantir_ponto(db, loja, app)
    todos = dict((loja.config or {}).get("delivery_apps") or {})
    todos[app] = dados
    _gravar(loja, "delivery_apps", todos)
    await db.commit()
    return _delivery_saida(loja, app)


@router.get("/delivery/pedidos")
async def pedidos_delivery(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    return await delivery_apps.recentes(db, ator.loja_id)  # type: ignore[arg-type]


@router.post("/delivery/{app}/simular", status_code=201)
async def simular_delivery(
    app: str,
    entrada: SimularIfood,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Só no modo de teste: põe um pedido no app de mentira com dois produtos do
    cardápio. Ele chega na cozinha na próxima rodada do worker (até 30 s)."""
    loja = await _loja(db, ator)
    if delivery_apps.config_app(loja, app)["provedor"] != "fake":
        raise ErroApi("app_nao_teste", "Simular só funciona no modo de teste.", 409)
    produtos = list(
        await db.scalars(
            select(Produto)
            .where(Produto.loja_id == loja.id, Produto.disponivel.is_(True))
            .order_by(Produto.ordem, Produto.nome)
            .limit(2)
        )
    )
    if not produtos:
        raise ErroApi("cardapio_vazio", "Cadastre produtos antes de simular.", 409)
    dados = delivery_apps.exemplo(app, produtos, entrada.modalidade)
    await db.commit()
    externo = await fake_delivery(app, loja.id, dados)
    return {"app": app, "externo_id": externo}
