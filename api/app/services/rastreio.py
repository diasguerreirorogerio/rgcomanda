"""Rastreio da entrega.

Ao passar o pedido para um entregador, nascem dois links:
- `/acompanhar/<token>` para o cliente: status da entrega e, enquanto o
  entregador está a caminho, a última posição dele no mapa;
- `/entregador/<token>` para o entregador: endereço do cliente, botões "Saí"
  e "Entreguei" e o envio da posição do celular (o navegador pede permissão).

Só a última posição fica guardada, e só enquanto a entrega anda: ao entregar
ou cancelar, ela é apagada. Posição mais velha que 10 minutos não é mostrada.
Com o WhatsApp ligado, o cliente recebe o link quando o pedido sai.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Entrega, Entregador, Loja, MensagemWhatsapp, Pedido, Sessao
from app.services import online, whatsapp

POSICAO_VALIDA = timedelta(minutes=10)
TEXTO_SAIU = "Olá, {nome}! Seu pedido nº {numero} da {loja} saiu para entrega. Acompanhe: {link}"


def _url(caminho: str, token: str | None) -> str | None:
    from app.config import get_settings

    if not token:
        return None
    return f"{get_settings().public_base_url.rstrip('/')}/{caminho}/{token}"


async def _por(db: AsyncSession, coluna: Any, token: str) -> tuple[Entrega, Loja]:
    if not 16 <= len(token) <= 64:
        raise ErroApi("nao_encontrado", "Entrega não encontrada.", 404)
    linha = (
        await db.execute(
            select(Entrega, Loja).join(Loja, Loja.id == Entrega.loja_id).where(coluna == token)
        )
    ).first()
    if linha is None:
        raise ErroApi("nao_encontrado", "Entrega não encontrada.", 404)
    return linha[0], linha[1]


async def por_rastreio(db: AsyncSession, token: str) -> tuple[Entrega, Loja]:
    return await _por(db, Entrega.rastreio_token, token)


async def por_entregador(db: AsyncSession, token: str) -> tuple[Entrega, Loja]:
    return await _por(db, Entrega.entregador_token, token)


def _posicao(e: Entrega, agora: datetime) -> dict[str, Any] | None:
    if e.status != "saiu" or e.lat is None or e.lng is None or e.posicao_em is None:
        return None
    if agora - e.posicao_em > POSICAO_VALIDA:
        return None
    return {
        "lat": float(e.lat),
        "lng": float(e.lng),
        "precisao_m": e.precisao_m,
        "atualizada_em": e.posicao_em.isoformat(),
    }


async def visao_cliente(db: AsyncSession, e: Entrega, loja: Loja) -> dict[str, Any]:
    entregador = await db.scalar(
        select(Entregador).where(Entregador.loja_id == e.loja_id, Entregador.id == e.entregador_id)
    )
    numero = await db.scalar(
        select(Pedido.numero)
        .where(Pedido.loja_id == e.loja_id, Pedido.sessao_id == e.sessao_id)
        .order_by(Pedido.criado_em)
        .limit(1)
    )
    primeiro = (entregador.nome.split() or [""])[0] if entregador else None
    return {
        "status": e.status,
        "numero": numero,
        "entregador": primeiro,
        "saiu_em": e.saiu_em.isoformat() if e.saiu_em else None,
        "entregue_em": e.entregue_em.isoformat() if e.entregue_em else None,
        "posicao": _posicao(e, datetime.now(UTC)),
        "loja": {"nome": loja.nome, "cor_primaria": loja.cor_primaria, "logo_url": loja.logo_url},
    }


async def visao_entregador(db: AsyncSession, e: Entrega, loja: Loja) -> dict[str, Any]:
    sessao = await db.scalar(
        select(Sessao).where(Sessao.loja_id == e.loja_id, Sessao.id == e.sessao_id)
    )
    dados = online.resumo(sessao.entrega if sessao else None) or {}
    numero = await db.scalar(
        select(Pedido.numero)
        .where(Pedido.loja_id == e.loja_id, Pedido.sessao_id == e.sessao_id)
        .order_by(Pedido.criado_em)
        .limit(1)
    )
    pendente = max(Decimal("0"), sessao.total - sessao.total_pago) if sessao else Decimal("0")
    return {
        "status": e.status,
        "numero": numero,
        "loja": loja.nome,
        "cliente": dados.get("nome"),
        "telefone": dados.get("telefone"),
        "endereco": dados.get("endereco"),
        "complemento": dados.get("complemento"),
        "bairro": dados.get("bairro"),
        "referencia": dados.get("referencia"),
        "receber": str(pendente),
        **online.pagamento_combinado(dados, pendente),
        "posicao_em": e.posicao_em.isoformat() if e.posicao_em else None,
    }


def gravar_posicao(
    e: Entrega, lat: Decimal, lng: Decimal, precisao_m: int | None, agora: datetime | None = None
) -> None:
    if e.status != "saiu":
        raise ErroApi(
            "entrega_parada",
            "A posição só é enviada depois de tocar em “Saí para entregar”.",
            409,
        )
    e.lat = lat.quantize(Decimal("0.000001"))
    e.lng = lng.quantize(Decimal("0.000001"))
    e.precisao_m = precisao_m
    e.posicao_em = agora or datetime.now(UTC)


async def avisar_saida(db: AsyncSession, loja: Loja, e: Entrega) -> bool:
    """WhatsApp ao cliente com o link de acompanhamento (uma vez por pedido)."""
    if not e.rastreio_token or not whatsapp.ativo(loja):
        return False
    sessao = await db.scalar(
        select(Sessao).where(Sessao.loja_id == e.loja_id, Sessao.id == e.sessao_id)
    )
    dados = (sessao.entrega if sessao else None) or {}
    telefone = whatsapp.numero_whatsapp(dados.get("telefone") or "")
    if len(telefone) < 12:
        return False
    pedido = await db.scalar(
        select(Pedido)
        .where(Pedido.loja_id == e.loja_id, Pedido.sessao_id == e.sessao_id)
        .order_by(Pedido.criado_em)
        .limit(1)
    )
    if pedido is None:
        return False
    ja = await db.scalar(
        select(MensagemWhatsapp.id).where(
            MensagemWhatsapp.loja_id == loja.id,
            MensagemWhatsapp.pedido_id == pedido.id,
            MensagemWhatsapp.motivo == "rastreio",
        )
    )
    if ja is not None:
        return False
    nome = (dados.get("nome") or "").split()
    db.add(
        MensagemWhatsapp(
            loja_id=loja.id,
            pedido_id=pedido.id,
            motivo="rastreio",
            telefone=telefone,
            texto=whatsapp.montar_texto(
                TEXTO_SAIU,
                nome=nome[0] if nome else "",
                numero=pedido.numero,
                loja=loja.nome,
                link=_url("acompanhar", e.rastreio_token),
            ),
            status="pendente",
            tentativas=0,
        )
    )
    return True


async def link_da_sessao(db: AsyncSession, sessao: Sessao) -> str | None:
    token = await db.scalar(
        select(Entrega.rastreio_token).where(
            Entrega.loja_id == sessao.loja_id,
            Entrega.sessao_id == sessao.id,
            Entrega.status != "cancelada",
        )
    )
    return _url("acompanhar", token)
