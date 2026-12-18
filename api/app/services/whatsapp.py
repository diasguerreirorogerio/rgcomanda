"""Aviso ao cliente pelo WhatsApp quando o pedido online fica pronto.

Configuração em `loja.config["whatsapp"]`: provedor ("desligado" | "fake" |
"evolution"), url, instancia, apikey (cifrada), avisar_pronto e os textos.
A mensagem entra numa fila (tabela `mensagem_whatsapp`) na mesma transação
da mudança de status; o worker envia e tenta de novo se falhar.
"""

import logging
import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, MensagemWhatsapp, Pedido, Sessao
from app.services.cifra import decifrar
from app.services.mensageria.whatsapp import (
    EnviadorWhatsapp,
    ErroEnvio,
    EvolutionWhatsapp,
    FakeWhatsapp,
)

log = logging.getLogger("app.whatsapp")

MAX_TENTATIVAS = 5
TEXTO_RETIRADA = "Olá, {nome}! Seu pedido nº {numero} na {loja} está pronto. Pode vir buscar."
TEXTO_ENTREGA = (
    "Olá, {nome}! Seu pedido nº {numero} na {loja} ficou pronto e já vai sair para entrega."
)

PADRAO: dict[str, Any] = {
    "provedor": "desligado",
    "url": "",
    "instancia": "",
    "apikey": "",
    "avisar_pronto": True,
    "texto_retirada": TEXTO_RETIRADA,
    "texto_entrega": TEXTO_ENTREGA,
}


def config_whatsapp(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("whatsapp") or {})}


def ativo(loja: Loja) -> bool:
    return config_whatsapp(loja)["provedor"] != "desligado"


def enviador(loja: Loja) -> EnviadorWhatsapp:
    cfg = config_whatsapp(loja)
    if cfg["provedor"] == "evolution":
        try:
            apikey = decifrar(cfg.get("apikey")).get("apikey", "") if cfg.get("apikey") else ""
        except ErroApi:
            apikey = ""
        return EvolutionWhatsapp(cfg["url"], cfg["instancia"], apikey)
    return FakeWhatsapp(str(loja.id))


def numero_whatsapp(telefone: str) -> str:
    """Só dígitos, com o 55 do Brasil quando vier só DDD + número."""
    d = re.sub(r"\D", "", telefone or "")
    return f"55{d}" if len(d) in (10, 11) else d


class _Seguro(dict):  # type: ignore[type-arg]
    def __missing__(self, chave: str) -> str:
        return "{" + chave + "}"


def montar_texto(modelo: str, **dados: Any) -> str:
    return modelo.format_map(_Seguro(**{k: v for k, v in dados.items() if v is not None}))[:1000]


async def avisar_pronto(db: AsyncSession, pedido: Pedido) -> bool:
    """Coloca o aviso na fila (uma vez por pedido). Chamado na mesma transação
    que marca o pedido como pronto. Só pedidos online com telefone."""
    loja = await db.get(Loja, pedido.loja_id)
    if loja is None or not ativo(loja):
        return False
    cfg = config_whatsapp(loja)
    if not cfg["avisar_pronto"]:
        return False
    sessao = await db.scalar(
        select(Sessao).where(Sessao.loja_id == pedido.loja_id, Sessao.id == pedido.sessao_id)
    )
    entrega = (sessao.entrega if sessao else None) or {}
    telefone = numero_whatsapp(entrega.get("telefone") or "")
    if len(telefone) < 12:
        return False
    modelo = (
        cfg["texto_entrega"] if entrega.get("modalidade") == "entrega" else cfg["texto_retirada"]
    )
    nome = (entrega.get("nome") or "").split()
    texto = montar_texto(
        modelo or TEXTO_RETIRADA,
        nome=nome[0] if nome else "",
        numero=pedido.numero,
        loja=loja.nome,
    )
    r = await db.execute(
        insert(MensagemWhatsapp)
        .values(
            loja_id=loja.id,
            pedido_id=pedido.id,
            motivo="pronto",
            telefone=telefone,
            texto=texto,
            status="pendente",
            tentativas=0,
        )
        .on_conflict_do_nothing(index_elements=["loja_id", "pedido_id", "motivo"])
    )
    return bool(r.rowcount)


async def enviar_pendentes(db: AsyncSession, loja: Loja, limite: int = 30) -> int:
    msgs = list(
        await db.scalars(
            select(MensagemWhatsapp)
            .where(MensagemWhatsapp.loja_id == loja.id, MensagemWhatsapp.status == "pendente")
            .order_by(MensagemWhatsapp.criado_em)
            .limit(limite)
            .with_for_update(skip_locked=True)
        )
    )
    if not msgs:
        return 0
    enviadas = 0
    try:
        env = enviador(loja)
    except ErroEnvio as e:
        for m in msgs:
            m.erro = str(e)[:300]
        await db.commit()
        return 0
    for m in msgs:
        m.tentativas += 1
        try:
            await env.enviar(m.telefone, m.texto)
        except ErroEnvio as e:
            m.erro = str(e)[:300]
            if m.tentativas >= MAX_TENTATIVAS:
                m.status = "falhou"
            log.warning("whatsapp_falhou", extra={"loja_id": str(loja.id), "erro": str(e)})
        else:
            m.status = "enviada"
            m.enviada_em = datetime.now(UTC)
            m.erro = None
            enviadas += 1
        await db.commit()
    return enviadas


def mensagem_saida(m: MensagemWhatsapp) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "pedido_id": str(m.pedido_id) if m.pedido_id else None,
        "cliente_fidelidade_id": str(m.cliente_fidelidade_id) if m.cliente_fidelidade_id else None,
        "motivo": m.motivo,
        "telefone": m.telefone,
        "texto": m.texto,
        "status": m.status,
        "tentativas": m.tentativas,
        "erro": m.erro,
        "criado_em": m.criado_em.isoformat() if m.criado_em else None,
        "enviada_em": m.enviada_em.isoformat() if m.enviada_em else None,
    }
