"""Cartão online no pedido e na conta (checkout hospedado no provedor).

Config por loja em `loja.config["cartao"]`: `ativo`, `psp` (fake |
mercadopago) e `credenciais` (cifradas). O pagamento fica em `Pagamento` com
método `cartao_online`, a referência própria em `txid` e o link do provedor em
`checkout_url`. A confirmação reaproveita o caminho do Pix
(`pix.confirmar`): libera o pedido online, recalcula a conta e fecha se pagou
tudo. Nunca pelo navegador: só webhook, conciliação ou consulta.
"""

import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import Loja, Pagamento, Sessao
from app.services import pix
from app.services.cifra import decifrar
from app.services.eventos import registrar
from app.services.pagamento.base import ErroPsp
from app.services.pagamento.cartao import CartaoProvider, FakeCartaoProvider
from app.services.pagamento.mercadopago import MercadoPagoProvider

log = logging.getLogger("app.cartao")

METODO = "cartao_online"
EXPIRA_S = 30 * 60  # tempo para o cliente digitar o cartão na página do provedor
PROVEDORES: dict[str, Callable[[dict[str, Any]], CartaoProvider]] = {
    "fake": FakeCartaoProvider,
    "mercadopago": MercadoPagoProvider,
}
NOME_PSP = {"fake": "Provedor de teste", "mercadopago": "Mercado Pago"}
# Campo → é segredo? (segredo só aparece como "preenchido" na leitura)
CAMPOS_PSP: dict[str, dict[str, bool]] = {
    "fake": {},
    "mercadopago": {"access_token": True, "segredo_webhook": True},
}


def config_cartao(loja: Loja) -> dict[str, Any]:
    cfg = dict((loja.config or {}).get("cartao") or {})
    cfg.setdefault("ativo", False)
    cfg.setdefault("psp", get_settings().cartao_provider_padrao)
    return cfg


def cartao_ativo(loja: Loja) -> bool:
    cfg = config_cartao(loja)
    return bool(cfg["ativo"]) and cfg["psp"] in PROVEDORES


def provider_da_loja(loja: Loja) -> CartaoProvider:
    cfg = config_cartao(loja)
    fabrica = PROVEDORES.get(cfg["psp"])
    if fabrica is None:
        raise ErroApi("psp_desconhecido", "Provedor de cartão não suportado.", 409)
    return fabrica(decifrar(cfg.get("credenciais")))


def url_webhook(loja: Loja, psp: str) -> str:
    base = get_settings().public_base_url.rstrip("/")
    return f"{base}/api/webhooks/cartao/{psp}/{loja.slug}"


def erro_psp(e: ErroPsp) -> ErroApi:
    return ErroApi("psp_indisponivel", str(e) or "O provedor do cartão não respondeu.", 502)


def cartao_saida(p: Pagamento, simulavel: bool = False) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "metodo": p.metodo,
        "valor": str(p.valor),
        "status": p.status,
        "checkout_url": p.checkout_url if p.status == "pendente" else None,
        "expira_em": p.expira_em.isoformat() if p.expira_em else None,
        "pago_em": p.pago_em.isoformat() if p.pago_em else None,
        "pedido_id": str(p.pedido_id) if p.pedido_id else None,
        "descricao": p.descricao,
        "simulavel": simulavel and p.psp == "fake" and p.status == "pendente",
    }


async def criar_checkout(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao: Sessao,
    valor: Decimal,
    url_retorno: str,  # "{id}" vira o id do pagamento
    pedido_id: uuid.UUID | None = None,
    descricao: str | None = None,
) -> Pagamento:
    """Abre o checkout do cartão. Reaproveita um pendente válido do mesmo valor
    e pedido (duplo toque não gera dois); outros pendentes de cartão desta conta
    expiram, para o cliente não pagar duas vezes."""
    from app.services.caixa import pendente, recalcular_pago

    if not cartao_ativo(loja):
        raise ErroApi("cartao_desligado", "Esta loja não recebe cartão online.", 409)
    if valor <= 0:
        raise ErroApi("valor_invalido", "Informe um valor maior que zero.", 422)
    await recalcular_pago(db, sessao)
    falta = pendente(sessao)
    if valor > falta:
        raise ErroApi(
            "valor_maior_que_pendente",
            "O valor passa do que falta pagar.",
            422,
            {"pendente": str(falta)},
        )
    agora = datetime.now(UTC)
    ativos = list(
        await db.scalars(
            select(Pagamento)
            .where(
                Pagamento.loja_id == loja.id,
                Pagamento.sessao_id == sessao.id,
                Pagamento.metodo == METODO,
                Pagamento.status == "pendente",
            )
            .with_for_update()
        )
    )
    for p in ativos:
        if p.valor == valor and p.pedido_id == pedido_id and p.expira_em and p.expira_em > agora:
            return p
    for p in ativos:
        p.status = "expirado"

    provider = provider_da_loja(loja)
    referencia = pix.gerar_txid(32)
    pag_id = uuid.uuid4()
    texto = descricao or "Conta"
    try:
        checkout = await provider.criar_checkout(
            valor=valor,
            referencia=referencia,
            descricao=f"{loja.nome} - {texto}",
            expira_s=EXPIRA_S,
            url_retorno=url_retorno.replace("{id}", str(pag_id)),
            url_notificacao=url_webhook(loja, provider.nome),
        )
    except ErroPsp as e:
        raise erro_psp(e) from None
    pag = Pagamento(
        id=pag_id,
        loja_id=loja.id,
        sessao_id=sessao.id,
        pedido_id=pedido_id,
        metodo=METODO,
        valor=valor,
        status="pendente",
        psp=provider.nome,
        txid=referencia,
        checkout_url=checkout.url,
        expira_em=checkout.expira_em,
        descricao=descricao,
    )
    db.add(pag)
    await db.flush()
    registrar(
        db,
        loja.id,
        "cartao.criado",
        ref_tabela="pagamento",
        ref_id=pag.id,
        dados={"psp": provider.nome, "referencia": referencia, "valor": str(valor)},
    )
    await db.commit()
    return pag


async def processar_referencia(db: AsyncSession, loja: Loja, referencia: str) -> str:
    """Consulta o provedor e aplica o resultado (webhook, conciliação, consulta)."""
    pag = await db.scalar(
        select(Pagamento).where(
            Pagamento.loja_id == loja.id,
            Pagamento.txid == referencia,
            Pagamento.metodo == METODO,
        )
    )
    if pag is None:
        return "desconhecido"
    if pag.status == "pago":
        return "pago"
    try:
        consulta = await provider_da_loja(loja).consultar(referencia)
    except (ErroPsp, ErroApi) as e:
        log.warning("cartao_consulta_falhou", extra={"referencia": referencia, "erro": str(e)})
        return pag.status
    if consulta.status == "paga" and pag.status in ("pendente", "expirado"):
        if consulta.valor_pago is not None and consulta.valor_pago < pag.valor:
            log.warning(
                "cartao_valor_menor",
                extra={"referencia": referencia, "pago": str(consulta.valor_pago)},
            )
            return pag.status
        await pix.confirmar(
            db, loja=loja, pag=pag, pago_em=consulta.pago_em, payload=consulta.bruto
        )
        return "pago"
    vencido = pag.expira_em and pag.expira_em < datetime.now(UTC) - timedelta(minutes=5)
    if pag.status == "pendente" and vencido:
        pag.status = "expirado"
        await db.commit()
        return "expirado"
    return pag.status


async def conciliar(db: AsyncSession, loja: Loja) -> dict[str, int]:
    """Job: consulta os checkouts pendentes (o webhook pode ter se perdido).
    Inclui os expirados há pouco: o cliente pode ter pago no último minuto."""
    totais = {"pagos": 0, "expirados": 0}
    desde = datetime.now(UTC) - timedelta(hours=2)
    refs = list(
        await db.scalars(
            select(Pagamento.txid).where(
                Pagamento.loja_id == loja.id,
                Pagamento.metodo == METODO,
                Pagamento.status.in_(("pendente", "expirado")),
                Pagamento.expira_em > desde,
            )
        )
    )
    for ref in refs:
        antes = await db.scalar(select(Pagamento.status).where(Pagamento.txid == ref))
        status = await processar_referencia(db, loja, ref)
        if status == "pago":
            totais["pagos"] += 1
        elif status == "expirado" and antes == "pendente":
            totais["expirados"] += 1
    return totais
