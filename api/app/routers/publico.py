"""Rotas públicas (sem login).

- `/publico/lojas/{slug}/cardapio`: cardápio por slug, só leitura (link para
  divulgar).
- `/publico/{qr_token}/...`: mesa/balcão/totem. A loja vem sempre do QR,
  nunca de parâmetro livre.
"""

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.erros import ErroApi
from app.models import Loja, PontoAtendimento, Sessao
from app.ratelimit import limitar
from app.schemas.pedido import PedidoCriado, PedidoEntrada
from app.services.cardapio import aplicar_horario, obter_estrutura
from app.services.pedido import (
    criar_pedido,
    hash_dispositivo,
    pedido_por_chave,
    sessao_saida,
    validar_idempotency_key,
)
from app.services.sessao import config_da_loja, loja_aberta, sessao_ativa_do_ponto
from app.tenancy import ativar_loja

router = APIRouter(prefix="/publico", tags=["público"])

PEDIDOS_POR_MINUTO_PONTO = 10
PEDIDOS_POR_MINUTO_IP = 20


def resposta_com_etag(request: Request, corpo: dict) -> Response:
    """JSON com ETag: o navegador revalida e recebe 304 se nada mudou."""
    dados = json.dumps(corpo, ensure_ascii=False, separators=(",", ":")).encode()
    etag = f'W/"{hashlib.sha256(dados).hexdigest()[:32]}"'
    cabecalhos = {"ETag": etag, "Cache-Control": "no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=cabecalhos)
    return Response(dados, media_type="application/json", headers=cabecalhos)


def _ip(request: Request) -> str:
    return request.client.host if request.client else "desconhecido"


@router.get("/lojas/{slug}/cardapio")
async def cardapio_da_loja(
    slug: str, request: Request, db: AsyncSession = Depends(get_db)
) -> Response:
    loja = await db.scalar(select(Loja).where(Loja.slug == slug.lower(), Loja.ativo.is_(True)))
    if loja is None:
        raise ErroApi("loja_nao_encontrada", "Loja não encontrada.", 404)
    await ativar_loja(db, loja.id)
    estrutura = await obter_estrutura(db, loja)
    return resposta_com_etag(request, aplicar_horario(estrutura, datetime.now(UTC)))


# --- Por QR --------------------------------------------------------------------------


async def _resolver_qr(db: AsyncSession, qr_token: str) -> tuple[Loja, PontoAtendimento]:
    """Resolve loja e ponto pelo token do QR e restringe a sessão à loja (RLS)."""
    if not 16 <= len(qr_token) <= 64:
        raise _qr_invalido()
    linha = (
        await db.execute(
            select(PontoAtendimento, Loja)
            .join(Loja, Loja.id == PontoAtendimento.loja_id)
            .where(PontoAtendimento.qr_token == qr_token)
        )
    ).first()
    if linha is None or not linha[0].ativo or not linha[1].ativo:
        raise _qr_invalido()
    ponto, loja = linha
    await ativar_loja(db, loja.id)
    return loja, ponto


def _qr_invalido() -> ErroApi:
    return ErroApi(
        "qr_invalido",
        "Este QR Code não está ativo. Peça ajuda a um atendente.",
        404,
    )


async def _sessao_visivel(
    db: AsyncSession, ponto: PontoAtendimento, x_sessao: str | None
) -> Sessao | None:
    """Mesa: a sessão aberta da mesa (todos na mesa veem a mesma conta).
    Balcão/totem: só a sessão cujo token o aparelho recebeu ao pedir."""
    if ponto.tipo == "mesa":
        return await sessao_ativa_do_ponto(db, ponto)
    if not x_sessao:
        return None
    return await db.scalar(
        select(Sessao).where(
            Sessao.loja_id == ponto.loja_id,
            Sessao.ponto_id == ponto.id,
            Sessao.token_acesso == x_sessao,
        )
    )


def _loja_publica(loja: Loja) -> dict[str, Any]:
    cfg = config_da_loja(loja)
    return {
        "nome": loja.nome,
        "slug": loja.slug,
        "logo_url": loja.logo_url,
        "cor_primaria": loja.cor_primaria,
        "mensagem_boas_vindas": cfg.get("mensagem_boas_vindas") or None,
        "aberta": loja_aberta(loja),
        "horario_funcionamento": cfg.get("horario_funcionamento") or None,
    }


@router.get("/{qr_token}")
async def abrir_qr(
    qr_token: str,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    """Loja, ponto e sessão atual. Não cria sessão: ela nasce no primeiro pedido,
    para que quem só olha o cardápio não ocupe a mesa."""
    loja, ponto = await _resolver_qr(db, qr_token)
    sessao = await _sessao_visivel(db, ponto, x_sessao)
    return {
        "loja": _loja_publica(loja),
        "ponto": {"tipo": ponto.tipo, "identificador": ponto.identificador},
        "sessao": (await sessao_saida(db, sessao)).model_dump(mode="json") if sessao else None,
    }


@router.get("/{qr_token}/cardapio")
async def cardapio_do_qr(
    qr_token: str, request: Request, db: AsyncSession = Depends(get_db)
) -> Response:
    loja, _ = await _resolver_qr(db, qr_token)
    estrutura = await obter_estrutura(db, loja)
    return resposta_com_etag(request, aplicar_horario(estrutura, datetime.now(UTC)))


@router.get("/{qr_token}/sessao")
async def sessao_do_qr(
    qr_token: str,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    _, ponto = await _resolver_qr(db, qr_token)
    sessao = await _sessao_visivel(db, ponto, x_sessao)
    if sessao is None:
        raise ErroApi("sessao_nao_encontrada", "Nenhum pedido aberto neste ponto.", 404)
    return (await sessao_saida(db, sessao)).model_dump(mode="json")


@router.post("/{qr_token}/pedidos", response_model=PedidoCriado)
async def enviar_pedido(
    qr_token: str,
    entrada: PedidoEntrada,
    request: Request,
    db: AsyncSession = Depends(get_db),
    idempotency_key: str | None = Header(default=None),
) -> JSONResponse:
    chave = validar_idempotency_key(idempotency_key)
    loja, ponto = await _resolver_qr(db, qr_token)
    if not loja_aberta(loja) and await pedido_por_chave(db, loja.id, chave) is None:
        raise ErroApi(
            "loja_fechada", "A loja está fechada agora. Volte no horário de atendimento.", 409
        )
    await limitar(f"pedido:ponto:{ponto.id}", PEDIDOS_POR_MINUTO_PONTO)
    await limitar(f"pedido:ip:{_ip(request)}", PEDIDOS_POR_MINUTO_IP)

    pedido, sessao, criado = await criar_pedido(
        db,
        loja=loja,
        ponto=ponto,
        entrada=entrada,
        origem="qr",
        idempotency_key=chave,
        dispositivo_hash=hash_dispositivo(_ip(request), request.headers.get("user-agent")),
    )
    saida = await sessao_saida(db, sessao)
    corpo = PedidoCriado(
        pedido=next(p for p in saida.pedidos if p.id == pedido.id),
        sessao=saida,
        sessao_token=sessao.token_acesso if ponto.tipo != "mesa" else None,
    )
    return JSONResponse(corpo.model_dump(mode="json"), status_code=201 if criado else 200)
