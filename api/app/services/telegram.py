"""Consulta pelo Telegram: o dono pergunta e o bot responde, só leitura.

Comandos: /vendas (hoje), /caixa (turnos abertos), /estoque (abaixo do mínimo
e validades), /ajuda e /id. Só os ids autorizados no admin recebem dados; para
qualquer outro chat o bot só diz o id dele (para o dono autorizar). O bot
nunca muda nada na loja.

O worker busca as mensagens novas a cada poucos segundos (`getUpdates`), sem
webhook: funciona com o servidor atrás de qualquer rede. Com `avisar_validade`,
o bot manda uma vez por dia a lista de lotes vencidos ou perto de vencer.

Config da loja (`loja.config["telegram"]`): `provedor` (desligado | fake | api),
`token` (cifrado), `autorizados` (ids de chat) e `avisar_validade`.
"""

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Insumo, Loja, Usuario
from app.redis import get_redis
from app.services import lotes, relatorios
from app.services.cifra import decifrar
from app.services.mensageria.telegram import BotTelegram, ErroTelegram, FakeTelegram, TelegramApi

log = logging.getLogger("app.telegram")

PADRAO: dict[str, Any] = {
    "provedor": "desligado",
    "token": "",
    "autorizados": [],
    "avisar_validade": True,
}
MAX_POR_RODADA = 30
AJUDA = (
    "Comandos do {loja}:\n"
    "/vendas: vendas de hoje\n"
    "/caixa: caixas abertos agora\n"
    "/estoque: insumos acabando e validades\n"
    "/id: o número deste chat\n"
    "Só consulta: nada é alterado pelo Telegram."
)


def config_telegram(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("telegram") or {})}


def ativo(loja: Loja) -> bool:
    return config_telegram(loja)["provedor"] != "desligado"


def bot(loja: Loja) -> BotTelegram:
    cfg = config_telegram(loja)
    if cfg["provedor"] == "api":
        try:
            token = decifrar(cfg["token"]).get("token", "") if cfg.get("token") else ""
        except ErroApi:
            token = ""
        return TelegramApi(token)
    return FakeTelegram(str(loja.id))


def _reais(v: Any) -> str:
    q = Decimal(str(v or 0)).quantize(Decimal("0.01"))
    inteiro, _, cent = f"{q:.2f}".partition(".")
    grupos = f"{int(inteiro):,}".replace(",", ".")
    return f"R$ {grupos},{cent}"


async def texto_vendas(db: AsyncSession, loja: Loja) -> str:
    hoje = datetime.now(UTC).astimezone(ZoneInfo(loja.fuso)).date()
    p = relatorios.periodo(hoje, hoje, loja.fuso)
    r = await relatorios.resumo(db, loja.id, p)
    return (
        f"{loja.nome}: vendas de hoje ({hoje:%d/%m})\n"
        f"Pedidos: {r['pedidos']} · {_reais(r['vendas'])}\n"
        f"Contas fechadas: {r['contas_fechadas']} · {_reais(r['total_contas'])}\n"
        f"Ticket médio: {_reais(r['ticket_medio'])}\n"
        f"Itens cancelados: {r['itens_cancelados']} ({_reais(r['valor_cancelado'])})"
    )


async def texto_caixa(db: AsyncSession, loja: Loja) -> str:
    from app.services.caixa import resumo_turno, turnos_abertos

    turnos = await turnos_abertos(db, loja.id)
    if not turnos:
        return f"{loja.nome}: nenhum caixa aberto agora."
    fuso = ZoneInfo(loja.fuso)
    linhas = [f"{loja.nome}: {len(turnos)} caixa(s) aberto(s)"]
    for t in turnos:
        operador = await db.scalar(select(Usuario.nome).where(Usuario.id == t.aberto_por))
        r = await resumo_turno(db, t)
        linhas.append(
            f"• {operador or 'Operador'} desde {t.aberto_em.astimezone(fuso):%H:%M}: "
            f"recebido {_reais(r['total_recebido'])}, "
            f"dinheiro na gaveta {_reais(r['dinheiro_esperado'])}"
        )
    return "\n".join(linhas)


async def texto_estoque(db: AsyncSession, loja: Loja) -> str:
    baixos = list(
        await db.scalars(
            select(Insumo)
            .where(
                Insumo.loja_id == loja.id,
                Insumo.ativo.is_(True),
                Insumo.estoque_minimo > 0,
                Insumo.saldo <= Insumo.estoque_minimo,
            )
            .order_by(Insumo.nome)
            .limit(30)
        )
    )
    partes = []
    if baixos:
        partes.append(
            "Abaixo do mínimo:\n"
            + "\n".join(
                f"• {i.nome}: {lotes._q(i.saldo)} {i.unidade} (mínimo {lotes._q(i.estoque_minimo)})"
                for i in baixos
            )
        )
    validade = lotes.texto_aviso(loja, await lotes.vencendo(db, loja))
    if validade:
        partes.append(validade)
    if not partes:
        return f"{loja.nome}: estoque em dia, nada abaixo do mínimo nem perto de vencer."
    return f"{loja.nome}\n" + "\n\n".join(partes)


async def responder(db: AsyncSession, loja: Loja, chat_id: int, texto: str) -> str:
    """Texto da resposta para a mensagem recebida (só leitura)."""
    cfg = config_telegram(loja)
    comando = (texto or "").strip().split()[0].lower() if (texto or "").strip() else ""
    comando = comando.split("@")[0]
    if comando == "/id":
        return f"O número deste chat é {chat_id}."
    if chat_id not in {int(x) for x in cfg["autorizados"]}:
        return (
            f"Este chat ainda não está autorizado. O número dele é {chat_id}: "
            "peça ao dono da loja para colocar no RG Comanda (Integrações > Telegram)."
        )
    if comando == "/vendas":
        return await texto_vendas(db, loja)
    if comando == "/caixa":
        return await texto_caixa(db, loja)
    if comando == "/estoque":
        return await texto_estoque(db, loja)
    return AJUDA.format(loja=loja.nome)


def _chave_offset(loja: Loja) -> str:
    return f"rgcomanda:telegram:offset:{loja.id}"


async def processar(db: AsyncSession, loja: Loja) -> int:
    """Uma rodada: lê as mensagens novas e responde. Devolve quantas respondeu."""
    r = get_redis()
    offset_bruto = await r.get(_chave_offset(loja))
    offset = int(offset_bruto) if offset_bruto else None
    try:
        b = bot(loja)
        atualizacoes = await b.atualizacoes(offset)
    except ErroTelegram as exc:
        log.warning("telegram_falhou", extra={"loja_id": str(loja.id), "erro": str(exc)})
        return 0
    respondidas = 0
    for u in atualizacoes[:MAX_POR_RODADA]:
        await r.set(_chave_offset(loja), int(u["update_id"]) + 1, ex=30 * 86400)
        msg = u.get("message") or {}
        chat_id = (msg.get("chat") or {}).get("id")
        if chat_id is None or not msg.get("text"):
            continue
        try:
            texto = await responder(db, loja, int(chat_id), str(msg["text"])[:200])
            await db.commit()  # só leitura: solta a transação
            await b.enviar(int(chat_id), texto)
            respondidas += 1
        except ErroTelegram as exc:
            log.warning("telegram_envio_falhou", extra={"loja_id": str(loja.id), "erro": str(exc)})
    return respondidas


async def avisar_validades(db: AsyncSession, loja: Loja) -> int:
    """Diário: manda aos chats autorizados os lotes vencidos ou perto de vencer."""
    cfg = config_telegram(loja)
    if not cfg["avisar_validade"] or not cfg["autorizados"]:
        return 0
    texto = lotes.texto_aviso(loja, await lotes.vencendo(db, loja))
    if not texto:
        return 0
    hoje = lotes.hoje(loja).isoformat()
    if not await get_redis().set(
        f"rgcomanda:telegram:validade:{loja.id}:{hoje}", "1", ex=2 * 86400, nx=True
    ):
        return 0  # já avisou hoje
    enviados = 0
    try:
        b = bot(loja)
        for chat_id in cfg["autorizados"]:
            await b.enviar(int(chat_id), f"{loja.nome}\n{texto}")
            enviados += 1
    except ErroTelegram as exc:
        log.warning("telegram_aviso_falhou", extra={"loja_id": str(loja.id), "erro": str(exc)})
    return enviados
