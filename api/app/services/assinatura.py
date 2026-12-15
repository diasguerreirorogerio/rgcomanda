"""Assinatura das lojas: preços dos planos, faturas mensais e cobrança por Pix.

- Todo dia o worker gera a fatura do mês para as lojas em plano pago
  (`gerar_faturas`) e aplica ou tira o bloqueio por atraso (`aplicar_bloqueios`).
- O mês em que a loja é criada não é cobrado.
- A loja paga pela tela Admin › Assinatura com Pix na conta da plataforma.
  Pix do banco integrado confirma por webhook ou consulta; Pix estático é
  confirmado à mão pelo superadmin.
- Atraso além da tolerância bloqueia só os pedidos pelo QR. A equipe continua
  entrando, para conseguir pagar.

Roda em sessão de dono do banco (sem RLS de loja): só plataforma, worker e o
próprio admin da loja (que filtra por `loja_id`) chegam aqui.
"""

import logging
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import Fatura, Loja, PlataformaConfig
from app.services.cifra import cifrar, decifrar
from app.services.eventos import registrar
from app.services.pagamento.base import ErroPsp, PixProvider
from app.services.pagamento.brcode import brcode_estatico
from app.services.pix import PROVEDORES, erro_psp, gerar_txid, qr_base64

log = logging.getLogger("app.assinatura")

CHAVE = "cobranca"
EXPIRA_FATURA_S = 24 * 3600
BLOQUEIO = "inadimplencia"
PLANOS = ("free", "basico", "pro")

CONFIG_PADRAO: dict[str, Any] = {
    "precos": {"free": "0.00", "basico": "0.00", "pro": "0.00"},
    "dia_vencimento": 10,
    "tolerancia_dias": 7,
    "pix": {"modo": "desligado", "psp": "efi", "chave": "", "nome_recebedor": "", "cidade": ""},
}


# --- Configuração --------------------------------------------------------------------


async def _linha(db: AsyncSession) -> PlataformaConfig | None:
    return await db.scalar(select(PlataformaConfig).where(PlataformaConfig.chave == CHAVE))


async def ler_config(db: AsyncSession) -> dict[str, Any]:
    linha = await _linha(db)
    dados = dict(linha.dados) if linha else {}
    cfg = {**CONFIG_PADRAO, **dados}
    cfg["precos"] = {**CONFIG_PADRAO["precos"], **(dados.get("precos") or {})}
    cfg["pix"] = {**CONFIG_PADRAO["pix"], **(dados.get("pix") or {})}
    return cfg


async def gravar_config(db: AsyncSession, cfg: dict[str, Any]) -> None:
    linha = await _linha(db)
    if linha is None:
        db.add(PlataformaConfig(chave=CHAVE, dados=cfg))
    else:
        linha.dados = cfg


def preco(cfg: dict[str, Any], plano: str) -> Decimal:
    return Decimal(str(cfg["precos"].get(plano) or "0")).quantize(Decimal("0.01"))


def credenciais(cfg: dict[str, Any]) -> dict[str, Any]:
    return decifrar(cfg["pix"].get("credenciais"))


def com_credenciais(cfg: dict[str, Any], cred: dict[str, Any]) -> dict[str, Any]:
    cred.setdefault("webhook_hmac", secrets.token_urlsafe(24))
    return {**cfg, "pix": {**cfg["pix"], "credenciais": cifrar(cred)}}


def provider(cfg: dict[str, Any]) -> PixProvider:
    fabrica = PROVEDORES.get(cfg["pix"]["psp"])
    if fabrica is None:
        raise ErroApi("psp_desconhecido", "Provedor Pix não suportado.", 409)
    cred = credenciais(cfg)
    cred.setdefault("chave", cfg["pix"].get("chave") or "")
    return fabrica(cred)


def url_webhook(psp: str) -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/api/webhooks/pix-plataforma/{psp}"


def pix_ativo(cfg: dict[str, Any]) -> bool:
    p = cfg["pix"]
    if p["modo"] == "estatico":
        return bool(p.get("chave"))
    return p["modo"] == "psp"


# --- Datas ---------------------------------------------------------------------------


def competencia_de(dia: date) -> date:
    return dia.replace(day=1)


def vencimento_de(competencia: date, dia_vencimento: int) -> date:
    return competencia.replace(day=max(1, min(int(dia_vencimento), 28)))


def hoje_brasil() -> date:
    # A plataforma cobra no horário de Brasília (as lojas podem ter outro fuso).
    return (datetime.now(UTC) - timedelta(hours=3)).date()


# --- Faturas -------------------------------------------------------------------------


def fatura_saida(f: Fatura, hoje: date | None = None) -> dict[str, Any]:
    hoje = hoje or hoje_brasil()
    pendente = f.status == "aberta" and f.copia_cola is not None
    return {
        "id": str(f.id),
        "loja_id": str(f.loja_id),
        "competencia": f.competencia.isoformat(),
        "plano": f.plano,
        "valor": str(f.valor),
        "vencimento": f.vencimento.isoformat(),
        "status": f.status,
        "vencida": f.status == "aberta" and f.vencimento < hoje,
        "modo": ("estatico" if f.psp == "estatico" else "psp") if f.psp else None,
        "copia_cola": f.copia_cola if pendente else None,
        "qr_base64": f.qr_base64 if pendente else None,
        "pix_expira_em": f.pix_expira_em.isoformat() if f.pix_expira_em else None,
        "pago_em": f.pago_em.isoformat() if f.pago_em else None,
        "pago_manual": f.pago_manual_por is not None,
        "simulavel": get_settings().is_dev and f.psp == "fake" and pendente,
    }


async def gerar_faturas(db: AsyncSession, hoje: date | None = None) -> int:
    """Cria a fatura do mês para cada loja ativa em plano com preço. Idempotente."""
    hoje = hoje or hoje_brasil()
    cfg = await ler_config(db)
    comp = competencia_de(hoje)
    ja = set(await db.scalars(select(Fatura.loja_id).where(Fatura.competencia == comp)))
    criadas = 0
    for loja in await db.scalars(select(Loja).where(Loja.ativo.is_(True))):
        valor = preco(cfg, loja.plano)
        if valor <= 0 or loja.id in ja:
            continue
        # O mês em que a loja foi criada não é cobrado.
        if competencia_de((loja.criado_em - timedelta(hours=3)).date()) >= comp:
            continue
        db.add(
            Fatura(
                loja_id=loja.id,
                competencia=comp,
                plano=loja.plano,
                valor=valor,
                vencimento=vencimento_de(comp, cfg["dia_vencimento"]),
                status="aberta",
            )
        )
        criadas += 1
    await db.commit()
    return criadas


async def _em_atraso(db: AsyncSession, loja_id: uuid.UUID, limite: date) -> bool:
    return (
        await db.scalar(
            select(Fatura.id)
            .where(
                Fatura.loja_id == loja_id,
                Fatura.status == "aberta",
                Fatura.vencimento < limite,
            )
            .limit(1)
        )
    ) is not None


async def atualizar_bloqueio(
    db: AsyncSession, loja: Loja, cfg: dict[str, Any], hoje: date | None = None
) -> bool:
    """Bloqueia (ou libera) os pedidos pelo QR conforme o atraso. Devolve se mudou."""
    hoje = hoje or hoje_brasil()
    limite = hoje - timedelta(days=int(cfg["tolerancia_dias"]))
    atrasada = await _em_atraso(db, loja.id, limite)
    if atrasada and loja.bloqueio is None:
        loja.bloqueio = BLOQUEIO
        registrar(db, loja.id, "assinatura.bloqueada", ref_tabela="loja", ref_id=loja.id)
        return True
    if not atrasada and loja.bloqueio == BLOQUEIO:
        loja.bloqueio = None
        registrar(db, loja.id, "assinatura.liberada", ref_tabela="loja", ref_id=loja.id)
        return True
    return False


async def aplicar_bloqueios(db: AsyncSession, hoje: date | None = None) -> dict[str, int]:
    cfg = await ler_config(db)
    total = {"bloqueadas": 0, "liberadas": 0}
    for loja in await db.scalars(select(Loja)):
        if await atualizar_bloqueio(db, loja, cfg, hoje):
            total["bloqueadas" if loja.bloqueio else "liberadas"] += 1
    await db.commit()
    return total


async def gerar_pix(db: AsyncSession, loja: Loja, fatura: Fatura) -> Fatura:
    """Cria (ou reaproveita, se ainda válida) a cobrança Pix da fatura."""
    if fatura.status != "aberta":
        raise ErroApi("fatura_fechada", "Esta fatura não está em aberto.", 409)
    cfg = await ler_config(db)
    if not pix_ativo(cfg):
        raise ErroApi(
            "pix_plataforma_desligado",
            "O pagamento por Pix ainda não está disponível. Fale com o suporte.",
            409,
        )
    agora = datetime.now(UTC)
    p = cfg["pix"]
    modo = "estatico" if p["modo"] == "estatico" else p["psp"]
    if fatura.copia_cola and fatura.psp == modo:
        if modo == "estatico" or (fatura.pix_expira_em and fatura.pix_expira_em > agora):
            return fatura
    txid = gerar_txid(32)
    descricao = f"Assinatura {fatura.competencia:%m/%Y} - {loja.nome}"[:140]
    if modo == "estatico":
        imagem = None
        copia = brcode_estatico(
            chave=p["chave"],
            nome=p.get("nome_recebedor") or get_settings().product_name,
            cidade=p.get("cidade") or "BRASIL",
            valor=fatura.valor,
            txid=txid[:25],
        )
        fatura.pix_expira_em = None
    else:
        try:
            cob = await provider(cfg).criar_cobranca(fatura.valor, txid, EXPIRA_FATURA_S, descricao)
        except ErroPsp as e:
            raise erro_psp(e) from None
        copia, imagem = cob.copia_cola, cob.qr_base64
        fatura.pix_expira_em = cob.expira_em
    fatura.txid = txid
    fatura.psp = modo
    fatura.copia_cola = copia
    fatura.qr_base64 = imagem or qr_base64(copia)
    await db.commit()
    await db.refresh(fatura)
    return fatura


async def confirmar_fatura(
    db: AsyncSession,
    fatura: Fatura,
    *,
    pago_em: datetime | None = None,
    manual_por: uuid.UUID | None = None,
    payload: dict[str, Any] | None = None,
) -> bool:
    """Marca a fatura como paga (idempotente) e libera a loja se nada mais atrasa."""
    if fatura.status == "paga":
        return False
    if fatura.status != "aberta":
        raise ErroApi("fatura_fechada", "Esta fatura não está em aberto.", 409)
    fatura.status = "paga"
    fatura.pago_em = pago_em or datetime.now(UTC)
    fatura.pago_manual_por = manual_por
    fatura.payload = payload
    loja = await db.get(Loja, fatura.loja_id)
    registrar(
        db,
        fatura.loja_id,
        "assinatura.paga",
        ref_tabela="fatura",
        ref_id=fatura.id,
        usuario_id=manual_por,
        dados={"valor": str(fatura.valor), "competencia": fatura.competencia.isoformat()},
    )
    await db.flush()
    if loja is not None:
        await atualizar_bloqueio(db, loja, await ler_config(db))
    await db.commit()
    return True


async def processar_txid(db: AsyncSession, txid: str) -> str:
    """Consulta o PSP e confirma a fatura se o valor foi pago."""
    fatura = await db.scalar(select(Fatura).where(Fatura.txid == txid).with_for_update())
    if fatura is None:
        return "desconhecido"
    if fatura.status != "aberta" or fatura.psp in (None, "estatico"):
        return fatura.status
    cfg = await ler_config(db)
    if cfg["pix"]["psp"] != fatura.psp:
        return "outro_psp"
    try:
        consulta = await provider(cfg).consultar(txid)
    except ErroPsp as e:
        log.warning("fatura_consulta_falhou", extra={"txid": txid, "erro": str(e)})
        return "erro"
    if consulta.status != "paga" or (consulta.valor_pago or 0) < fatura.valor:
        return consulta.status
    await confirmar_fatura(db, fatura, pago_em=consulta.pago_em, payload=consulta.bruto)
    log.info("fatura_paga", extra={"loja_id": str(fatura.loja_id), "txid": txid})
    return "paga"


async def conciliar(db: AsyncSession) -> int:
    """Consulta no PSP as faturas com Pix ainda válido (ou vencido há pouco)."""
    agora = datetime.now(UTC)
    txids = list(
        await db.scalars(
            select(Fatura.txid).where(
                Fatura.status == "aberta",
                Fatura.txid.is_not(None),
                Fatura.psp.not_in(("estatico",)),
                Fatura.pix_expira_em > agora - timedelta(hours=1),
            )
        )
    )
    await db.commit()
    pagas = 0
    for txid in txids:
        if txid and await processar_txid(db, txid) == "paga":
            pagas += 1
    return pagas


async def cobrar(db: AsyncSession, hoje: date | None = None) -> dict[str, int]:
    """Job diário: gera faturas do mês e aplica os bloqueios."""
    criadas = await gerar_faturas(db, hoje)
    return {"faturas": criadas, **await aplicar_bloqueios(db, hoje)}
