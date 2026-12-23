"""Admin: configurações da loja e do Pix.

As credenciais do PSP são gravadas cifradas (Fernet) e nunca voltam na
resposta: o admin só vê quais campos estão preenchidos.
"""

import secrets
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import Loja, PontoAtendimento
from app.perfis import AREAS
from app.schemas.cardapio import HorarioDisponivel
from app.schemas.comum import Dinheiro
from app.services import avaliacoes, cartao, online, pix
from app.services.cardapio import invalidar_cache
from app.services.cifra import cifrar, decifrar
from app.services.pagamento.base import ErroPsp
from app.services.pagamento.efi import EfiPixProvider
from app.services.sessao import config_da_loja
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin", tags=["admin"])

admin = exigir_perfil(*AREAS["admin"])

# Campos de credencial por PSP; os marcados como segredo nunca são devolvidos.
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


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.scalar(select(Loja).where(Loja.id == ator.loja_id).with_for_update())
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


# --- Configurações gerais --------------------------------------------------------------


class DiaEspecial(BaseModel):
    """Feriado ou data com horário próprio (vale no lugar do horário normal)."""

    data: date
    fechado: bool = True
    inicio: str | None = None
    fim: str | None = None
    motivo: str = Field(default="", max_length=60)

    @model_validator(mode="after")
    def _horario(self) -> "DiaEspecial":
        self.motivo = " ".join(self.motivo.split())
        if self.fechado:
            self.inicio = self.fim = None
        else:
            if not self.inicio or not self.fim:
                raise ValueError("informe quando abre e fecha nesse dia")
            HorarioDisponivel(inicio=self.inicio, fim=self.fim)
        return self


class ConfigLoja(BaseModel):
    exigir_pagamento_antecipado: bool
    aceitar_pagar_no_caixa: bool
    taxa_servico_pct: Dinheiro = Field(ge=Decimal("0"), le=Decimal("30"))
    exigir_confirmacao_primeiro_pedido: bool
    fechar_conta_paga_auto: bool = True
    sem_preparo_ja_entregue: bool = False
    cozinha_alerta_amarelo_min: int = Field(ge=1, le=240)
    cozinha_alerta_vermelho_min: int = Field(ge=1, le=480)
    sessao_inatividade_horas: int = Field(ge=1, le=72)
    horario_funcionamento: HorarioDisponivel | None = None
    horarios_extras: list[HorarioDisponivel] = Field(default_factory=list, max_length=14)
    dias_especiais: list[DiaEspecial] = Field(default_factory=list, max_length=100)
    mensagem_boas_vindas: str = Field(default="", max_length=280)
    wifi_nome: str = Field(default="", max_length=32)
    wifi_senha: str = Field(default="", max_length=63)
    comissao_pct: Dinheiro = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("50"))
    # Couvert artístico e consumação mínima, por pessoa, só em mesa (0 = sem).
    couvert_valor: Dinheiro = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("999"))
    consumacao_minima_valor: Dinheiro = Field(
        default=Decimal("0"), ge=Decimal("0"), le=Decimal("9999")
    )
    meta_dia: Dinheiro = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("9999999"))
    mostrar_tempo_preparo: bool = False
    mostrar_mais_pedidos: bool = False
    max_unidades_pedido: int = Field(default=0, ge=0, le=99)
    # Só o dono muda (a rota confere).
    desconto_max_gerente_pct: Dinheiro = Field(
        default=Decimal("100"), ge=Decimal("0"), le=Decimal("100")
    )
    limite_gaveta: Dinheiro = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("9999999"))
    # Avaliação no Google: depois de uma nota boa, o cliente vê o link.
    google_avaliacao_url: str = Field(default="", max_length=300)
    google_avaliacao_nota_minima: int = Field(default=5, ge=1, le=5)

    @field_validator("dias_especiais")
    @classmethod
    def _datas(cls, v: list[DiaEspecial]) -> list[DiaEspecial]:
        if len({d.data for d in v}) != len(v):
            raise ValueError("há duas linhas para a mesma data")
        return sorted(v, key=lambda d: d.data)

    @field_validator("google_avaliacao_url")
    @classmethod
    def _google(cls, v: str) -> str:
        v = v.strip()
        if v and not avaliacoes.link_google_valido(v):
            raise ValueError(
                "use o link de avaliação do Google (https://g.page/... ou do Google Maps)"
            )
        return v

    @field_validator("cozinha_alerta_vermelho_min")
    @classmethod
    def _vermelho(cls, v: int, info: Any) -> int:
        amarelo = info.data.get("cozinha_alerta_amarelo_min")
        if amarelo is not None and v <= amarelo:
            raise ValueError("o alerta vermelho deve vir depois do amarelo")
        return v


def _config_saida(loja: Loja) -> dict[str, Any]:
    cfg = config_da_loja(loja)
    return {
        **{k: cfg.get(k) for k in ConfigLoja.model_fields},
        "taxa_servico_pct": str(
            Decimal(str(cfg.get("taxa_servico_pct") or "0")).quantize(Decimal("0.01"))
        ),
        "comissao_pct": str(Decimal(str(cfg.get("comissao_pct") or "0")).quantize(Decimal("0.01"))),
        "couvert_valor": str(
            Decimal(str(cfg.get("couvert_valor") or "0")).quantize(Decimal("0.01"))
        ),
        "consumacao_minima_valor": str(
            Decimal(str(cfg.get("consumacao_minima_valor") or "0")).quantize(Decimal("0.01"))
        ),
        "meta_dia": str(Decimal(str(cfg.get("meta_dia") or "0")).quantize(Decimal("0.01"))),
        "desconto_max_gerente_pct": str(
            Decimal(str(cfg.get("desconto_max_gerente_pct", "100"))).quantize(Decimal("0.01"))
        ),
        "limite_gaveta": str(
            Decimal(str(cfg.get("limite_gaveta") or "0")).quantize(Decimal("0.01"))
        ),
        "google_avaliacao_url": cfg.get("google_avaliacao_url") or "",
        "google_avaliacao_nota_minima": int(cfg.get("google_avaliacao_nota_minima") or 5),
        "horario_funcionamento": cfg.get("horario_funcionamento") or None,
        "pix_ativo": pix.pix_ativo(loja),
    }


@router.get("/config")
async def ver_config(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _config_saida(await _loja(db, ator))


@router.put("/config")
async def salvar_config(
    entrada: ConfigLoja, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    if ator.perfil != "dono":
        # Gerente não aumenta o próprio limite; tela antiga sem o campo não apaga.
        atual = Decimal(str(config_da_loja(loja).get("desconto_max_gerente_pct", "100")))
        if "desconto_max_gerente_pct" not in entrada.model_fields_set:
            entrada.desconto_max_gerente_pct = atual
        elif entrada.desconto_max_gerente_pct != atual:
            raise ErroApi("somente_dono", "Só o dono muda o limite de desconto do gerente.", 403)
    dados = entrada.model_dump(mode="json")
    dados["horario_funcionamento"] = dados["horario_funcionamento"] or {}
    loja.config = {**(loja.config or {}), **dados}
    await db.commit()
    await invalidar_cache(ator.loja_id)
    await db.refresh(loja)
    return _config_saida(loja)


# --- Pedido online (retirada e entrega) -----------------------------------------------


class BairroEntrega(BaseModel):
    nome: str = Field(min_length=2, max_length=60)
    taxa: Dinheiro = Field(ge=Decimal("0"), le=Decimal("999"))

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        return " ".join(v.split())


class ConfigOnline(BaseModel):
    ativo: bool
    retirada: bool
    entrega: bool
    bairros: list[BairroEntrega] = Field(default_factory=list, max_length=200)
    pedido_minimo: Dinheiro = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("9999"))
    tempo_retirada_min: int = Field(default=20, ge=1, le=480)
    tempo_entrega_min: int = Field(default=50, ge=1, le=480)
    pagamento: Literal["pix", "na_entrega"] = "pix"
    cartao: bool = False
    agendamento: bool = False
    agendamento_dias: int = Field(default=2, ge=0, le=14)

    @field_validator("bairros")
    @classmethod
    def _sem_repetir(cls, v: list[BairroEntrega]) -> list[BairroEntrega]:
        nomes = [online._chave(b.nome) for b in v]
        if len(nomes) != len(set(nomes)):
            raise ValueError("bairro repetido")
        return v


async def _online_saida(db: AsyncSession, loja: Loja) -> dict[str, Any]:
    c = online.config_online(loja)
    base = get_settings().public_base_url.rstrip("/")
    return {
        **ConfigOnline.model_validate(c).model_dump(mode="json"),
        "link": f"{base}/p/{loja.slug}",
        "pix_ativo": pix.pix_ativo(loja),
        "cartao_ativo": cartao.cartao_ativo(loja),
    }


@router.get("/online")
async def ver_online(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return await _online_saida(db, await _loja(db, ator))


@router.put("/online")
async def salvar_online(
    entrada: ConfigOnline, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    if entrada.ativo and not (entrada.retirada or entrada.entrega):
        raise ErroApi("sem_modalidade", "Ligue a retirada, a entrega ou as duas.", 422)
    if entrada.ativo and entrada.entrega and not entrada.bairros:
        raise ErroApi("sem_bairros", "Cadastre ao menos um bairro com a taxa de entrega.", 422)
    loja = await _loja(db, ator)
    loja.config = {**(loja.config or {}), "online": entrada.model_dump(mode="json")}
    if entrada.ativo:
        await online.garantir_ponto(db, loja)
    else:
        await db.execute(
            update(PontoAtendimento)
            .where(PontoAtendimento.loja_id == loja.id, PontoAtendimento.tipo == "online")
            .values(ativo=False)
        )
    await db.commit()
    await db.refresh(loja)
    return await _online_saida(db, loja)


# --- Pix ---------------------------------------------------------------------------------


def _url_webhook(loja: Loja, psp: str) -> str:
    base = get_settings().public_base_url.rstrip("/")
    return f"{base}/api/webhooks/pix/{psp}/{loja.slug}"


def _pix_saida(loja: Loja) -> dict[str, Any]:
    cfg = pix.config_pix(loja)
    try:
        cred = decifrar(cfg.get("credenciais"))
    except ErroApi:
        cred = {}
    campos = CAMPOS_PSP.get(cfg["psp"], {})
    return {
        "modo": cfg["modo"],
        "psp": cfg["psp"],
        "chave": cfg.get("chave") or "",
        "nome_recebedor": cfg.get("nome_recebedor") or "",
        "cidade": cfg.get("cidade") or "",
        # Segredos: só se estão preenchidos.
        "credenciais": {
            k: (bool(cred.get(k)) if segredo else cred.get(k)) for k, segredo in campos.items()
        },
        "url_webhook": _url_webhook(loja, cfg["psp"]) if cfg["modo"] == "psp" else None,
        "psps": [{"id": k, "nome": pix.NOME_PSP[k]} for k in CAMPOS_PSP],
        "ativo": pix.pix_ativo(loja),
    }


class ConfigPix(BaseModel):
    modo: Literal["desligado", "estatico", "psp"]
    psp: Literal["fake", "efi"] = "fake"
    chave: str = Field(default="", max_length=77)
    nome_recebedor: str = Field(default="", max_length=60)
    cidade: str = Field(default="", max_length=40)
    # Só os campos enviados (não vazios) substituem os gravados.
    credenciais: dict[str, Any] = Field(default_factory=dict)

    @field_validator("chave", "nome_recebedor", "cidade")
    @classmethod
    def _limpar(cls, v: str) -> str:
        return v.strip()


@router.get("/pix")
async def ver_pix(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _pix_saida(await _loja(db, ator))


@router.put("/pix")
async def salvar_pix(
    entrada: ConfigPix, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    if entrada.modo == "psp" and entrada.psp == "fake" and get_settings().app_env == "prod":
        raise ErroApi("psp_de_teste", "O PSP de teste não pode ser usado em produção.", 422)
    loja = await _loja(db, ator)
    atual = pix.config_pix(loja)
    if (
        entrada.modo != "desligado"
        and not entrada.chave
        and not (entrada.modo == "psp" and entrada.psp == "fake")
    ):
        raise ErroApi("chave_obrigatoria", "Informe a chave Pix da loja.", 422)
    if entrada.modo == "estatico" and get_settings().app_env == "prod" and not entrada.cidade:
        raise ErroApi("cidade_obrigatoria", "Informe a cidade do recebedor.", 422)
    try:
        cred = decifrar(atual.get("credenciais")) if atual.get("psp") == entrada.psp else {}
    except ErroApi:
        cred = {}
    campos = CAMPOS_PSP[entrada.psp]
    for k, v in entrada.credenciais.items():
        if k not in campos:
            continue
        if isinstance(v, str):
            v = v.strip()
            if v:
                cred[k] = v
        elif isinstance(v, bool) and not campos[k]:
            cred[k] = v
    cred["chave"] = entrada.chave
    # Segredo do webhook (vai na URL cadastrada no PSP: ?hmac=...).
    cred.setdefault("webhook_hmac", secrets.token_urlsafe(24))
    loja.config = {
        **(loja.config or {}),
        "pix": {
            "modo": entrada.modo,
            "psp": entrada.psp,
            "chave": entrada.chave,
            "nome_recebedor": entrada.nome_recebedor,
            "cidade": entrada.cidade,
            "credenciais": cifrar(cred),
        },
    }
    await db.commit()
    await db.refresh(loja)
    return _pix_saida(loja)


@router.post("/pix/testar")
async def testar_pix(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Confere credenciais no PSP. Na Efí, também cadastra a URL do webhook."""
    loja = await _loja(db, ator)
    cfg = pix.config_pix(loja)
    if cfg["modo"] == "desligado":
        raise ErroApi("pix_desligado", "Ative o Pix antes de testar.", 409)
    if cfg["modo"] == "estatico":
        exemplo = pix.brcode_estatico(
            chave=cfg["chave"],
            nome=cfg.get("nome_recebedor") or loja.nome,
            cidade=cfg.get("cidade") or "BRASIL",
            valor=Decimal("0.01"),
        )
        return {
            "ok": True,
            "mensagem": "Pague o Pix de R$ 0,01 e confira se cai na conta da loja.",
            "copia_cola": exemplo,
            "qr_base64": pix.qr_base64(exemplo),
        }
    provider = pix.provider_da_loja(loja)
    try:
        mensagem = await provider.testar()
        if isinstance(provider, EfiPixProvider):
            cred = decifrar(cfg.get("credenciais"))
            url = f"{_url_webhook(loja, 'efi')}?hmac={cred['webhook_hmac']}&ignorar="
            await provider.registrar_webhook(url)
            mensagem += " Webhook cadastrado."
    except ErroPsp as e:
        return {"ok": False, "mensagem": str(e)}
    return {"ok": True, "mensagem": mensagem}


# --- Cartão online -------------------------------------------------------------------------


def _cartao_saida(loja: Loja) -> dict[str, Any]:
    cfg = cartao.config_cartao(loja)
    try:
        cred = decifrar(cfg.get("credenciais"))
    except ErroApi:
        cred = {}
    campos = cartao.CAMPOS_PSP.get(cfg["psp"], {})
    return {
        "ativo": cfg["ativo"],
        "psp": cfg["psp"],
        "credenciais": {
            k: (bool(cred.get(k)) if segredo else cred.get(k)) for k, segredo in campos.items()
        },
        "url_webhook": cartao.url_webhook(loja, cfg["psp"]),
        "psps": [{"id": k, "nome": cartao.NOME_PSP[k]} for k in cartao.CAMPOS_PSP],
        "pronto": cartao.cartao_ativo(loja),
    }


class ConfigCartao(BaseModel):
    ativo: bool
    psp: Literal["fake", "mercadopago"] = "fake"
    # Só os campos enviados (não vazios) substituem os gravados.
    credenciais: dict[str, str] = Field(default_factory=dict)


@router.get("/cartao")
async def ver_cartao(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _cartao_saida(await _loja(db, ator))


@router.put("/cartao")
async def salvar_cartao(
    entrada: ConfigCartao, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    if entrada.ativo and entrada.psp == "fake" and get_settings().app_env == "prod":
        raise ErroApi("psp_de_teste", "O provedor de teste não pode ser usado em produção.", 422)
    loja = await _loja(db, ator)
    atual = cartao.config_cartao(loja)
    try:
        cred = decifrar(atual.get("credenciais")) if atual.get("psp") == entrada.psp else {}
    except ErroApi:
        cred = {}
    campos = cartao.CAMPOS_PSP[entrada.psp]
    for k, v in entrada.credenciais.items():
        if k in campos and v.strip():
            cred[k] = v.strip()
    if entrada.ativo and entrada.psp == "mercadopago" and not cred.get("access_token"):
        raise ErroApi("config_incompleta", "Informe o access token do Mercado Pago.", 422)
    loja.config = {
        **(loja.config or {}),
        "cartao": {"ativo": entrada.ativo, "psp": entrada.psp, "credenciais": cifrar(cred)},
    }
    await db.commit()
    await db.refresh(loja)
    return _cartao_saida(loja)


@router.post("/cartao/testar")
async def testar_cartao(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Confere as credenciais no provedor (não cobra nada)."""
    loja = await _loja(db, ator)
    try:
        mensagem = await cartao.provider_da_loja(loja).testar()
    except ErroPsp as e:
        return {"ok": False, "mensagem": str(e)}
    return {"ok": True, "mensagem": mensagem}
