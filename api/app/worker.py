"""Worker ARQ: jobs em segundo plano.

- `expirar_sessoes`: a cada 10 min, regra 6.1 (sessões paradas) e LGPD.
- `conciliar_pix`: a cada 2 min, consulta no PSP as cobranças pendentes
  (caso um webhook se perca) e vence o Pix estático expirado.
- Apps de delivery, Telegram, lista de espera e vale-presente: ver cada job.
"""

import logging
from datetime import UTC, datetime
from typing import Any

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal
from app.logs import configurar_logs
from app.models import Loja
from app.services import (
    aniversario,
    assinatura,
    cartao,
    delivery_apps,
    fidelidade,
    fila_espera,
    ifood,
    nfce,
    operacao,
    pix,
    telegram,
    vales,
    whatsapp,
)
from app.services.sessao import expirar_sessoes_inativas
from app.tenancy import ativar_loja

log = logging.getLogger("app.worker")


async def ping(ctx: dict[str, Any]) -> str:
    """Job trivial usado para verificar que o worker está processando."""
    return "pong"


async def heartbeat(ctx: dict[str, Any]) -> None:
    await ctx["redis"].set("rgcomanda:worker:heartbeat", "1", ex=180)
    log.info("worker_heartbeat")


async def expirar_sessoes(ctx: dict[str, Any]) -> dict[str, int]:
    """Percorre as lojas ativas, uma transação por loja."""
    totais = {"canceladas": 0, "sinalizadas": 0, "nomes_apagados": 0}
    async with SessionLocal() as db:
        lojas = list(await db.scalars(select(Loja).where(Loja.ativo.is_(True))))
        await db.commit()
        for loja in lojas:
            try:
                r = await expirar_sessoes_inativas(db, loja, datetime.now(UTC))
                await db.commit()
            except Exception:
                await db.rollback()
                log.exception("expirar_sessoes_falhou", extra={"loja_id": str(loja.id)})
                continue
            for k, v in r.items():
                totais[k] += v
    if any(totais.values()):
        log.info("sessoes_expiradas", extra=totais)
    return totais


async def conciliar_pix(ctx: dict[str, Any]) -> dict[str, int]:
    totais = {"pagos": 0, "expirados": 0}
    async with SessionLocal() as db:
        lojas = [
            loja
            for loja in await db.scalars(select(Loja).where(Loja.ativo.is_(True)))
            if pix.config_pix(loja)["modo"] != "desligado"
        ]
        await db.commit()
    for loja in lojas:
        # Uma sessão por loja: o RLS fica preso à loja ativada.
        async with SessionLocal() as db:
            try:
                await ativar_loja(db, loja.id)
                loja_db = await db.scalar(select(Loja).where(Loja.id == loja.id))
                r = await pix.conciliar(db, loja_db)
            except Exception:
                await db.rollback()
                log.exception("conciliar_pix_falhou", extra={"loja_id": str(loja.id)})
                continue
        for k, v in r.items():
            totais[k] += v
    if any(totais.values()):
        log.info("pix_conciliado", extra=totais)
    return totais


async def expirar_cashback(ctx: dict[str, Any]) -> int:
    """Diário: saldo de cashback parado além da validade da loja expira."""
    total = 0
    async with SessionLocal() as db:
        lojas = list(await db.scalars(select(Loja).where(Loja.ativo.is_(True))))
        await db.commit()
        for loja in lojas:
            try:
                total += await fidelidade.expirar(db, loja, datetime.now(UTC))
                await db.commit()
            except Exception:
                await db.rollback()
                log.exception("expirar_cashback_falhou", extra={"loja_id": str(loja.id)})
    if total:
        log.info("cashback_expirado", extra={"clientes": total})
    return total


async def _por_loja(nome: str, quer: Any, faz: Any) -> int:
    """Roda `faz(db, loja)` em cada loja ativa que `quer(loja)`, uma sessão por loja
    (o RLS fica preso à loja ativada). Falha em uma loja não para as outras."""
    async with SessionLocal() as db:
        ids = [
            loja.id
            for loja in await db.scalars(select(Loja).where(Loja.ativo.is_(True)))
            if quer(loja)
        ]
        await db.commit()
    total = 0
    for loja_id in ids:
        async with SessionLocal() as db:
            try:
                await ativar_loja(db, loja_id)
                loja = await db.scalar(select(Loja).where(Loja.id == loja_id))
                total += int(await faz(db, loja) or 0)
                await db.commit()
            except Exception:
                await db.rollback()
                log.exception(f"{nome}_falhou", extra={"loja_id": str(loja_id)})
    if total:
        log.info(nome, extra={"total": total})
    return total


async def receber_ifood(ctx: dict[str, Any]) -> int:
    """Pedidos novos e cancelamentos do iFood; avisa o iFood de pedido confirmado e pronto."""
    return await _por_loja("receber_ifood", ifood.ativo, ifood.processar)


async def emitir_nfce(ctx: dict[str, Any]) -> int:
    """NFC-e pendentes (contas fechadas) e as que ficaram em processamento."""
    return await _por_loja("emitir_nfce", nfce.ativo, nfce.processar_pendentes)


async def enviar_whatsapp(ctx: dict[str, Any]) -> int:
    """Avisos de pedido pronto na fila do WhatsApp."""
    return await _por_loja("enviar_whatsapp", whatsapp.ativo, whatsapp.enviar_pendentes)


async def cupons_aniversario(ctx: dict[str, Any]) -> int:
    """Cupom de aniversário do mês para os clientes da fidelidade (com aviso)."""
    return await _por_loja("cupons_aniversario", aniversario.ativo, aniversario.gerar)


async def receber_delivery(ctx: dict[str, Any]) -> int:
    """Pedidos novos do Rappi, 99Food e aiqfome; avisa o app de confirmado e pronto."""
    return await _por_loja("receber_delivery", delivery_apps.algum_ativo, delivery_apps.processar)


async def responder_telegram(ctx: dict[str, Any]) -> int:
    """Perguntas do dono pelo Telegram (só leitura)."""
    return await _por_loja("responder_telegram", telegram.ativo, telegram.processar)


async def avisar_validades(ctx: dict[str, Any]) -> int:
    """Uma vez por dia: lotes vencidos ou perto de vencer para o Telegram do dono."""
    return await _por_loja("avisar_validades", telegram.ativo, telegram.avisar_validades)


async def expirar_fila(ctx: dict[str, Any]) -> int:
    """Lista de espera: chamado que não veio e fila esquecida de um dia para o outro."""
    return await _por_loja(
        "expirar_fila",
        lambda loja: bool(((loja.config or {}).get("fila_espera") or {}).get("ativo")),
        fila_espera.expirar_chamados,
    )


async def conciliar_vales(ctx: dict[str, Any]) -> int:
    """Vale-presente comprado online: consulta no PSP os Pix ainda pendentes."""
    return await _por_loja("conciliar_vales", pix.pix_ativo, vales.conciliar)


async def expirar_vales(ctx: dict[str, Any]) -> int:
    """Diário: vale vencido e compra online que ninguém pagou."""
    return await _por_loja("expirar_vales", lambda loja: True, vales.expirar)


async def reabrir_produtos(ctx: dict[str, Any]) -> int:
    """Produto esgotado só por hoje volta ao cardápio de madrugada."""
    return await _por_loja("reabrir_produtos", lambda loja: True, operacao.reabrir_produtos)


async def aplicar_precos(ctx: dict[str, Any]) -> int:
    """Mudança de preço agendada entra no começo do dia da loja."""
    return await _por_loja("aplicar_precos", lambda loja: True, operacao.aplicar_precos_agendados)


async def startup(ctx: dict[str, Any]) -> None:
    configurar_logs(get_settings().log_level)
    log.info("worker_iniciado")


async def cobrar_assinaturas(ctx: dict[str, Any]) -> dict[str, int]:
    """Faturas do mês e bloqueio por atraso (uma vez por dia)."""
    async with SessionLocal() as db:
        r = await assinatura.cobrar(db)
    if any(r.values()):
        log.info("assinaturas_cobradas", extra=r)
    return r


async def conciliar_cartao(ctx: dict[str, Any]) -> dict[str, int]:
    """Consulta no provedor os checkouts de cartão ainda pendentes."""
    totais = {"pagos": 0, "expirados": 0}

    def quer(loja: Loja) -> bool:
        return cartao.cartao_ativo(loja)

    async def faz(db: AsyncSession, loja: Loja) -> None:
        for k, v in (await cartao.conciliar(db, loja)).items():
            totais[k] += v

    await _por_loja("conciliar_cartao", quer, faz)
    if any(totais.values()):
        log.info("conciliar_cartao", extra=totais)
    return totais


async def conciliar_faturas(ctx: dict[str, Any]) -> int:
    async with SessionLocal() as db:
        pagas = await assinatura.conciliar(db)
    if pagas:
        log.info("faturas_conciliadas", extra={"pagas": pagas})
    return pagas


class WorkerSettings:
    functions = [
        ping,
        expirar_sessoes,
        conciliar_pix,
        conciliar_cartao,
        cobrar_assinaturas,
        conciliar_faturas,
        expirar_cashback,
        emitir_nfce,
        enviar_whatsapp,
        cupons_aniversario,
        receber_delivery,
        responder_telegram,
        avisar_validades,
        expirar_fila,
        conciliar_vales,
        expirar_vales,
        reabrir_produtos,
        aplicar_precos,
    ]
    cron_jobs = [
        cron(heartbeat, second=0),
        cron(expirar_sessoes, minute=set(range(0, 60, 10)), second=30),
        cron(conciliar_pix, minute=set(range(0, 60, 2)), second=15),
        cron(conciliar_cartao, minute=set(range(1, 60, 2)), second=15),
        cron(conciliar_faturas, minute=set(range(1, 60, 2)), second=45),
        # 06:20 em Brasília (09:20 UTC); roda de novo às 18:20 por segurança.
        cron(cobrar_assinaturas, hour={9, 21}, minute=20, second=0),
        cron(expirar_cashback, hour=6, minute=40, second=0),
        cron(emitir_nfce, second={10, 40}),
        cron(enviar_whatsapp, second={5, 25, 45}),
        cron(receber_ifood, second={0, 30}),
        # 09:05 em Brasília (12:05 UTC) e de novo às 15:05 para quem entrou de manhã.
        cron(cupons_aniversario, hour={12, 18}, minute=5, second=0),
        cron(receber_delivery, second={15, 45}),
        cron(responder_telegram, second=set(range(2, 60, 5))),
        # 08:10 em Brasília (11:10 UTC).
        cron(avisar_validades, hour=11, minute=10, second=0),
        cron(expirar_fila, minute=set(range(3, 60, 5)), second=20),
        cron(conciliar_vales, minute=set(range(0, 60, 2)), second=50),
        cron(expirar_vales, hour=7, minute=5, second=0),
        cron(reabrir_produtos, minute=set(range(0, 60, 5)), second=35),
        # Aos segundos 5, para o preço novo valer logo depois da meia-noite.
        cron(aplicar_precos, minute=set(range(0, 60, 5)), second=5),
    ]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
