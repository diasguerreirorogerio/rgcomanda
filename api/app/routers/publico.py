"""Rotas públicas (sem login).

- `/publico/lojas/{slug}/cardapio`: cardápio por slug, só leitura (link para
  divulgar).
- `/publico/{qr_token}/...`: mesa/balcão/totem. A loja vem sempre do QR,
  nunca de parâmetro livre.
"""

import asyncio
import hashlib
import json
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.erros import ErroApi
from app.models import Loja, Pagamento, Pedido, PontoAtendimento, Sessao
from app.ratelimit import limitar
from app.redis import get_redis
from app.schemas.comum import Dinheiro
from app.schemas.pedido import PedidoCriado, PedidoEntrada
from app.services import (
    agendamento,
    avaliacoes,
    cartao,
    fidelidade,
    horarios,
    limites,
    online,
    operacao,
    pix,
    promocoes,
)
from app.services.cardapio import (
    aplicar_horario,
    config_idiomas,
    obter_estrutura,
    traduzir,
    visivel_ao_cliente,
)
from app.services.chamados import criar_chamado
from app.services.eventos import assinatura, para_cliente, proxima, publicar, registrar
from app.services.pagamento.base import ErroPsp
from app.services.pagamento.cartao import FakeCartaoProvider
from app.services.pagamento.fake import FakePixProvider
from app.services.pedido import (
    criar_pedido,
    hash_dispositivo,
    pedido_por_chave,
    sessao_saida,
    validar_idempotency_key,
)
from app.services.sessao import (
    config_da_loja,
    loja_aberta,
    sessao_ativa_do_ponto,
    sessao_para_pedido,
)
from app.tenancy import ativar_loja

router = APIRouter(prefix="/publico", tags=["público"])

# Mesa: um ponto é uma sessão (10 pedidos/min). Balcão e totem atendem muita
# gente pelo mesmo QR, então o limite do ponto é maior.
PEDIDOS_POR_MINUTO_PONTO = 10
PEDIDOS_POR_MINUTO_BALCAO = 30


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
    slug: str,
    request: Request,
    idioma: Literal["pt", "en", "es"] | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> Response:
    loja = await db.scalar(select(Loja).where(Loja.slug == slug.lower(), Loja.ativo.is_(True)))
    if loja is None:
        raise ErroApi("loja_nao_encontrada", "Loja não encontrada.", 404)
    await ativar_loja(db, loja.id)
    estrutura = await limites.aplicar_no_cardapio(
        db, loja, visivel_ao_cliente(await obter_estrutura(db, loja))
    )
    return resposta_com_etag(
        request, traduzir(aplicar_horario(estrutura, datetime.now(UTC)), idioma)
    )


@router.get("/lojas/{slug}/online")
async def pedido_online_da_loja(slug: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Link de divulgação `/p/<slug>`: devolve o token do ponto online da loja."""
    loja = await db.scalar(select(Loja).where(Loja.slug == slug.lower(), Loja.ativo.is_(True)))
    if loja is None or not online.config_online(loja)["ativo"]:
        raise ErroApi("online_desligado", "Esta loja não está recebendo pedidos online.", 404)
    await ativar_loja(db, loja.id)
    ponto = await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.loja_id == loja.id,
            PontoAtendimento.tipo == "online",
            PontoAtendimento.ativo.is_(True),
        )
    )
    if ponto is None:
        raise ErroApi("online_desligado", "Esta loja não está recebendo pedidos online.", 404)
    return {"qr_token": ponto.qr_token}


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


def _loja_publica(loja: Loja, ponto: PontoAtendimento | None = None) -> dict[str, Any]:
    cfg = config_da_loja(loja)
    extra: dict[str, Any] = {}
    pausa = operacao.pausa_ate(loja)
    abre = horarios.proxima_abertura(loja)
    if ponto is not None and ponto.tipo == "online":
        extra["online"] = online.publico(loja)
    elif ponto is not None and cfg.get("wifi_nome"):
        # Só para quem está na loja: o link de pedido online é público.
        extra["wifi"] = {"nome": cfg["wifi_nome"], "senha": cfg.get("wifi_senha") or None}
    return {
        **extra,
        "nome": loja.nome,
        "slug": loja.slug,
        "logo_url": loja.logo_url,
        "cor_primaria": loja.cor_primaria,
        "mensagem_boas_vindas": cfg.get("mensagem_boas_vindas") or None,
        "aberta": loja_aberta(loja) and not loja.bloqueio,
        # Fechada: quando abre de novo e, em feriado ou dia especial, o motivo.
        "abre_em": abre.isoformat() if abre else None,
        "aviso_dia": horarios.aviso_do_dia(loja),
        # Cozinha cheia: a equipe segurou os pedidos do cliente até esta hora.
        "pausada_ate": pausa.isoformat() if pausa else None,
        # Mensalidade em atraso: o cardápio aparece, mas sem pedidos pelo QR.
        "indisponivel": bool(loja.bloqueio),
        "horario_funcionamento": cfg.get("horario_funcionamento") or None,
        "pix": pix.config_pix(loja)["modo"] if pix.pix_ativo(loja) else None,
        # No link de pedido online vale a escolha da tela "Pedido online".
        "cartao_online": (
            online.formas_antecipadas(loja)["aceita_cartao"]
            if ponto is not None and ponto.tipo == "online"
            else cartao.cartao_ativo(loja)
        ),
        "pagamento_antecipado": bool(cfg.get("exigir_pagamento_antecipado"))
        and pix.pix_ativo(loja),
        "aceita_pagar_no_caixa": cfg.get("aceitar_pagar_no_caixa", True) is not False,
        "fidelidade": fidelidade.publico(loja),
        # Cardápio em outros idiomas: o cliente escolhe no celular (?idioma=).
        "idiomas": ["pt", *config_idiomas(loja)["ativos"]],
        "boas_vindas_idiomas": config_idiomas(loja)["boas_vindas"],
    }


@router.get("/{qr_token}")
async def abrir_qr(
    qr_token: str,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    """Loja, ponto e sessão atual. Mesa (regra 6.1): ler o QR já ocupa a mesa,
    reaproveitando a sessão aberta ou criando uma, se a loja estiver aberta.
    Sessão sem pedidos é cancelada sozinha após o tempo de inatividade.
    Balcão e totem: a sessão nasce no pedido."""
    loja, ponto = await _resolver_qr(db, qr_token)
    sessao = await _sessao_visivel(db, ponto, x_sessao)
    if sessao is None and ponto.tipo == "mesa" and loja_aberta(loja) and not loja.bloqueio:
        sessao = await sessao_para_pedido(db, ponto)
        registrar(
            db,
            loja.id,
            "sessao.aberta",
            ref_tabela="sessao",
            ref_id=sessao.id,
            dados={"origem": "qr"},
        )
        await db.commit()
        await publicar(
            loja.id,
            "sessao.atualizada",
            sessao_id=sessao.id,
            ponto_id=ponto.id,
            identificador=ponto.identificador,
        )
    return {
        "loja": {
            **_loja_publica(loja, ponto),
            "tempo_preparo_min": (
                await operacao.tempo_preparo(db, loja) if ponto.tipo != "online" else None
            ),
        },
        "ponto": {"tipo": ponto.tipo, "identificador": ponto.identificador},
        "sessao": (await sessao_saida(db, sessao)).model_dump(mode="json") if sessao else None,
    }


@router.get("/{qr_token}/cardapio")
async def cardapio_do_qr(
    qr_token: str,
    request: Request,
    idioma: Literal["pt", "en", "es"] | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> Response:
    loja, _ = await _resolver_qr(db, qr_token)
    estrutura = await limites.aplicar_no_cardapio(
        db, loja, visivel_ao_cliente(await obter_estrutura(db, loja))
    )
    return resposta_com_etag(
        request, traduzir(aplicar_horario(estrutura, datetime.now(UTC)), idioma)
    )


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
    corpo = (await sessao_saida(db, sessao)).model_dump(mode="json")
    if sessao.entrega:
        from app.services.rastreio import link_da_sessao

        corpo["rastreio_url"] = await link_da_sessao(db, sessao)
    return corpo


@router.get("/{qr_token}/agendamento")
async def horarios_para_agendar(
    qr_token: str,
    modalidade: Literal["retirada", "entrega"] = Query(),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Dias e horários em que o pedido online pode ser marcado."""
    loja, ponto = await _resolver_qr(db, qr_token)
    if ponto.tipo != "online" or loja.bloqueio:
        return []
    return [
        {"data": dia.isoformat(), "horarios": [h.isoformat() for h in vagas]}
        for dia, vagas in agendamento.horarios(loja, modalidade)
    ]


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
    # Agendado não depende de a loja estar aberta agora: `criar_pedido` confere a hora marcada.
    marcado = (
        ponto.tipo == "online"
        and entrada.entrega is not None
        and entrada.entrega.agendado_para is not None
    )
    if ((not marcado and not loja_aberta(loja)) or loja.bloqueio) and await pedido_por_chave(
        db, loja.id, chave
    ) is None:
        if loja.bloqueio:
            raise ErroApi(
                "pedidos_indisponiveis",
                "Os pedidos pelo QR Code estão indisponíveis nesta loja. Chame o atendente.",
                409,
            )
        raise ErroApi(
            "loja_fechada", "A loja está fechada agora. Volte no horário de atendimento.", 409
        )
    pausa = None if marcado else operacao.pausa_ate(loja)
    if pausa and await pedido_por_chave(db, loja.id, chave) is None:
        hora = pausa.astimezone(ZoneInfo(loja.fuso)).strftime("%H:%M")
        raise ErroApi(
            "pedidos_pausados",
            f"A cozinha está com muitos pedidos. Tente de novo a partir das {hora}.",
            409,
            {"pausada_ate": pausa.isoformat()},
        )
    await limitar(
        f"pedido:ponto:{ponto.id}",
        PEDIDOS_POR_MINUTO_PONTO if ponto.tipo == "mesa" else PEDIDOS_POR_MINUTO_BALCAO,
    )
    if limite_ip := get_settings().rate_limit_pedidos_ip_min:
        await limitar(f"pedido:ip:{_ip(request)}", limite_ip)

    pedido, sessao, criado = await criar_pedido(
        db,
        loja=loja,
        ponto=ponto,
        entrada=entrada,
        origem="online" if ponto.tipo == "online" else "qr",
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


# --- Chamados ------------------------------------------------------------------------


class ChamadoEntrada(BaseModel):
    tipo: Literal["garcom", "conta"]
    # Do que precisa, para o garçom já levar. Só vale ao chamar o garçom.
    motivo: Literal["talheres", "copo_gelo", "limpar", "duvida"] | None = None


@router.post("/{qr_token}/chamados")
async def chamar(
    qr_token: str,
    entrada: ChamadoEntrada,
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> JSONResponse:
    """Chamar o garçom ou pedir a conta. Tocar de novo não duplica o chamado."""
    _, ponto = await _resolver_qr(db, qr_token)
    if ponto.tipo == "online":
        raise ErroApi("chamado_indisponivel", "Chamados só existem nas mesas.", 409)
    await limitar(f"chamado:ponto:{ponto.id}", 6)
    await limitar(f"chamado:ip:{_ip(request)}", 12)
    sessao = await _sessao_visivel(db, ponto, x_sessao)
    chamado, sessao, criado = await criar_chamado(
        db,
        ponto=ponto,
        sessao=sessao,
        tipo=entrada.tipo,
        motivo=entrada.motivo if entrada.tipo == "garcom" else None,
    )
    corpo = {
        "chamado": {"id": str(chamado.id), "tipo": chamado.tipo, "status": chamado.status},
        "sessao": (await sessao_saida(db, sessao)).model_dump(mode="json"),
    }
    return JSONResponse(corpo, status_code=201 if criado else 200)


# --- Fidelidade ---------------------------------------------------------------------


class FidelidadeEntrada(BaseModel):
    telefone: str = Field(min_length=10, max_length=20)
    nome: str | None = Field(default=None, max_length=60)
    # Opcional: com a data, o cliente ganha o cupom de aniversário no mês.
    nascimento: date | None = None
    # Indique um amigo: código de quem indicou (só vale no primeiro cadastro).
    codigo_indicacao: str | None = Field(default=None, max_length=12)
    # LGPD: o celular só é guardado com o aceite explícito.
    aceite: bool

    @field_validator("nascimento")
    @classmethod
    def _nascimento(cls, v: date | None) -> date | None:
        if v is not None and not (date(1900, 1, 1) <= v <= date.today()):
            raise ValueError("Data de nascimento inválida.")
        return v


@router.post("/{qr_token}/fidelidade")
async def entrar_na_fidelidade(
    qr_token: str,
    entrada: FidelidadeEntrada,
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    """O cliente informa o celular para ganhar cashback nesta conta."""
    loja, ponto = await _resolver_qr(db, qr_token)
    await limitar(f"fidelidade:ip:{_ip(request)}", 5)
    await limitar(f"fidelidade:ponto:{ponto.id}", 10)
    if not entrada.aceite:
        raise ErroApi("aceite_obrigatorio", "Marque que concorda em participar.", 422)
    sessao = await _sessao_do_cliente(db, ponto, x_sessao)
    await fidelidade.identificar(
        db,
        loja,
        sessao,
        entrada.telefone,
        entrada.nome,
        entrada.nascimento,
        codigo_indicacao=entrada.codigo_indicacao,
    )
    registrar(
        db,
        loja.id,
        "fidelidade.identificado",
        ref_tabela="sessao",
        ref_id=sessao.id,
        dados={"origem": "cliente"},
    )
    await db.commit()
    return (await sessao_saida(db, sessao)).model_dump(mode="json")


# --- Cupom --------------------------------------------------------------------------


class CupomEntrada(BaseModel):
    codigo: str | None = Field(default=None, max_length=30)


@router.post("/{qr_token}/cupom")
async def usar_cupom(
    qr_token: str,
    entrada: CupomEntrada,
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    """O cliente aplica (ou, com código vazio, tira) um cupom na conta aberta."""
    loja, ponto = await _resolver_qr(db, qr_token)
    await limitar(f"cupom:ip:{_ip(request)}", 10)
    await limitar(f"cupom:ponto:{ponto.id}", 20)
    sessao = await _sessao_do_cliente(db, ponto, x_sessao)
    sessao = await promocoes.aplicar_cupom_na_conta(
        db, loja=loja, sessao_id=sessao.id, codigo=entrada.codigo or None, usuario_id=None
    )
    return (await sessao_saida(db, sessao)).model_dump(mode="json")


# --- Avaliação ----------------------------------------------------------------------


class AvaliacaoEntrada(BaseModel):
    sessao_id: uuid.UUID
    nota: int = Field(ge=1, le=5)
    comentario: str | None = Field(default=None, max_length=500)


@router.post("/{qr_token}/avaliacao", status_code=201)
async def avaliar(
    qr_token: str,
    entrada: AvaliacaoEntrada,
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    """Nota de 1 a 5 (e comentário) para a conta que acabou de fechar."""
    loja, ponto = await _resolver_qr(db, qr_token)
    await limitar(f"avaliacao:ip:{_ip(request)}", 10)
    a = await avaliacoes.avaliar(
        db,
        ponto=ponto,
        sessao_id=entrada.sessao_id,
        nota=entrada.nota,
        comentario=entrada.comentario,
        x_sessao=x_sessao,
    )
    # Nota boa: convida o cliente a avaliar a loja no Google (link da config).
    return {"id": str(a.id), "nota": a.nota, "google_url": avaliacoes.convite_google(loja, a.nota)}


# --- Pix ----------------------------------------------------------------------------


METODOS_CLIENTE = ("pix_online", "cartao_online")


class PixEntrada(BaseModel):
    # Sem valor: o que falta pagar. Com pedido_id: o valor do pedido que
    # aguarda pagamento antecipado.
    valor: Dinheiro | None = None
    pedido_id: uuid.UUID | None = None


async def _sessao_do_cliente(
    db: AsyncSession, ponto: PontoAtendimento, x_sessao: str | None
) -> Sessao:
    sessao = await _sessao_visivel(db, ponto, x_sessao)
    if sessao is None or sessao.status not in ("aberta", "conta_solicitada"):
        raise ErroApi("sessao_nao_encontrada", "Nenhuma conta aberta neste ponto.", 404)
    return sessao


async def _valor_a_pagar(
    db: AsyncSession, loja: Loja, ponto: PontoAtendimento, sessao: Sessao, entrada: PixEntrada
) -> tuple[Decimal, uuid.UUID | None, str]:
    """(valor, pedido_id, descrição) do que o cliente vai pagar: a conta (toda
    ou parte) ou um pedido que aguarda pagamento antecipado."""
    if entrada.pedido_id:
        pedido = await db.scalar(
            select(Pedido).where(
                Pedido.loja_id == loja.id,
                Pedido.sessao_id == sessao.id,
                Pedido.id == entrada.pedido_id,
            )
        )
        if pedido is None or pedido.status != "aguardando_pagamento":
            raise ErroApi("pedido_nao_aguarda_pagamento", "Este pedido não aguarda pagamento.", 409)
        valor = pedido.total
        if ponto.tipo == "online":
            # Pedido online: um pedido por conta, e a entrega vai junto.
            valor += sessao.taxa_entrega - sessao.cupom_desconto
        return valor, pedido.id, f"Pedido {pedido.numero:03d}"
    from app.services.caixa import pendente, recalcular_pago

    await recalcular_pago(db, sessao)
    valor = entrada.valor if entrada.valor is not None else pendente(sessao)
    return valor, None, "Conta" if entrada.valor is None else "Parte da conta"


@router.post("/{qr_token}/pagamentos/pix", status_code=201)
async def pagar_pix(
    qr_token: str,
    entrada: PixEntrada,
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    """Gera a cobrança Pix da conta (total ou parte) ou de um pedido com
    pagamento antecipado. A confirmação vem só do PSP (webhook/consulta)."""
    loja, ponto = await _resolver_qr(db, qr_token)
    await limitar(f"pix:ponto:{ponto.id}", 10)
    await limitar(f"pix:ip:{_ip(request)}", 20)
    sessao = await _sessao_do_cliente(db, ponto, x_sessao)
    valor, pedido_id, descricao = await _valor_a_pagar(db, loja, ponto, sessao, entrada)
    pag = await pix.criar_pix(
        db,
        loja=loja,
        sessao=sessao,
        valor=valor,
        metodo="pix_online",
        pedido_id=pedido_id,
        descricao=descricao,
    )
    return pix.pix_saida(pag, get_settings().is_dev)


@router.post("/{qr_token}/pagamentos/cartao", status_code=201)
async def pagar_cartao(
    qr_token: str,
    entrada: PixEntrada,
    request: Request,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    """Abre o checkout do cartão no provedor e devolve o link. O cliente paga
    lá e volta para a conta; a confirmação vem só do provedor."""
    loja, ponto = await _resolver_qr(db, qr_token)
    await limitar(f"cartao:ponto:{ponto.id}", 10)
    await limitar(f"cartao:ip:{_ip(request)}", 20)
    aceita = (
        online.formas_antecipadas(loja)["aceita_cartao"]
        if ponto.tipo == "online"
        else cartao.cartao_ativo(loja)
    )
    if not aceita:
        raise ErroApi("cartao_desligado", "Esta loja não recebe cartão online.", 409)
    sessao = await _sessao_do_cliente(db, ponto, x_sessao)
    valor, pedido_id, descricao = await _valor_a_pagar(db, loja, ponto, sessao, entrada)
    base = get_settings().public_base_url.rstrip("/")
    volta = f"/p/{loja.slug}" if ponto.tipo == "online" else f"/m/{qr_token}"
    pag = await cartao.criar_checkout(
        db,
        loja=loja,
        sessao=sessao,
        valor=valor,
        url_retorno=f"{base}{volta}?pagamento={{id}}",
        pedido_id=pedido_id,
        descricao=descricao,
    )
    return cartao.cartao_saida(pag, get_settings().is_dev)


def _saida_pagamento(pag: Pagamento, simulavel: bool) -> dict[str, Any]:
    if pag.metodo == cartao.METODO:
        return cartao.cartao_saida(pag, simulavel)
    return pix.pix_saida(pag, simulavel)


def _uuid(valor: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(valor))
    except ValueError:
        return None


async def _pix_do_cliente(
    db: AsyncSession,
    ponto: PontoAtendimento,
    x_sessao: str | None,
    pagamento_id: str,
    *,
    incluir_encerradas: bool = False,
) -> Pagamento:
    """Pix online da conta que o cliente enxerga.

    `incluir_encerradas` (só leitura do status): aceita também o Pix de uma
    conta deste mesmo ponto que já foi fechada, por exemplo pelo fechamento
    automático no instante em que o Pix confirmou. Sem isso o celular perdia
    o "pago" e ficava esperando o banco para sempre. Balcão/totem continuam
    exigindo o token da sessão do aparelho.
    """
    pid = _uuid(pagamento_id)
    pag = None
    if pid is not None and incluir_encerradas:
        filtros = [
            Sessao.loja_id == ponto.loja_id,
            Sessao.ponto_id == ponto.id,
            Pagamento.loja_id == ponto.loja_id,
            Pagamento.id == pid,
            Pagamento.metodo.in_(METODOS_CLIENTE),
        ]
        if ponto.tipo != "mesa":
            filtros.append(Sessao.token_acesso == (x_sessao or "\x00"))
        pag = await db.scalar(
            select(Pagamento).join(Sessao, Sessao.id == Pagamento.sessao_id).where(*filtros)
        )
    elif pid is not None:
        sessao = await _sessao_visivel(db, ponto, x_sessao)
        if sessao is not None:
            pag = await db.scalar(
                select(Pagamento).where(
                    Pagamento.loja_id == ponto.loja_id,
                    Pagamento.sessao_id == sessao.id,
                    Pagamento.id == pid,
                    Pagamento.metodo.in_(METODOS_CLIENTE),
                )
            )
    if pag is None:
        raise ErroApi("nao_encontrado", "Pagamento não encontrado.", 404)
    return pag


@router.get("/{qr_token}/pagamentos/{pagamento_id}")
async def ver_pix(
    qr_token: str,
    pagamento_id: str,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    """Status do Pix ou do cartão (o navegador só lê; quem confirma é o
    provedor)."""
    loja, ponto = await _resolver_qr(db, qr_token)
    pag = await _pix_do_cliente(db, ponto, x_sessao, pagamento_id, incluir_encerradas=True)
    if pag.metodo == cartao.METODO and pag.status == "pendente" and pag.psp != "fake":
        # Na volta do checkout o webhook pode atrasar: consulta o provedor, no
        # máximo a cada 15 s por pagamento.
        if await get_redis().set(f"rgcomanda:cartao:consulta:{pag.id}", "1", nx=True, ex=15):
            await cartao.processar_referencia(db, loja, pag.txid)
            await db.refresh(pag)
    return _saida_pagamento(pag, get_settings().is_dev)


class Simulacao(BaseModel):
    aprovar: bool = True  # cartão: False simula cartão recusado


@router.post("/{qr_token}/pagamentos/{pagamento_id}/simular")
async def simular_pix(
    qr_token: str,
    pagamento_id: str,
    entrada: Simulacao | None = None,
    db: AsyncSession = Depends(get_db),
    x_sessao: str | None = Header(default=None),
) -> dict[str, Any]:
    """Só em APP_ENV=dev: "paga" a cobrança no PSP de teste. A confirmação segue
    o caminho real (consulta ao PSP), como faria o webhook."""
    if not get_settings().is_dev:
        raise ErroApi("nao_encontrado", "Rota não encontrada.", 404)
    entrada = entrada or Simulacao()
    loja, ponto = await _resolver_qr(db, qr_token)
    pag = await _pix_do_cliente(db, ponto, x_sessao, pagamento_id)
    if pag.psp != "fake":
        raise ErroApi("nao_simulavel", "Só o PSP de teste simula pagamento.", 409)
    if pag.metodo == cartao.METODO:
        try:
            await FakeCartaoProvider({}).simular(pag.txid, aprovar=entrada.aprovar)
        except ErroPsp as e:
            raise ErroApi("nao_simulavel", str(e), 409) from None
        await cartao.processar_referencia(db, loja, pag.txid)
        await db.refresh(pag)
        return cartao.cartao_saida(pag, True)
    try:
        await FakePixProvider({}).simular_pagamento(pag.txid)
    except ErroPsp as e:
        raise ErroApi("nao_simulavel", str(e), 409) from None
    await pix.processar_txid(db, loja, pag.txid)
    await db.refresh(pag)
    return pix.pix_saida(pag, True)


# --- Tempo real (SSE) ----------------------------------------------------------------

SSE_PING_S = 15
SSE_DURACAO_MAX_S = 3600  # o navegador reconecta sozinho


def _sse(evento: str, dados: dict[str, Any]) -> str:
    return f"event: {evento}\ndata: {json.dumps(dados, ensure_ascii=False)}\n\n"


async def fluxo_cliente(
    request: Request,
    loja_id: Any,
    ponto_id: Any,
    tipo_ponto: str,
    sessao_id: Any,
    *,
    duracao_max_s: float = SSE_DURACAO_MAX_S,
    espera_s: float = 1.0,
) -> AsyncIterator[str]:
    """Eventos do ponto para o cliente. Mensagens curtas: o cliente recarrega
    a sessão ao receber `pedido` ou `chamado`."""
    async with assinatura(loja_id) as ps:
        yield f"retry: 3000\n\n{_sse('ola', {})}"
        inicio = ultimo_ping = time.monotonic()
        while time.monotonic() - inicio < duracao_max_s:
            if await request.is_disconnected():
                break
            ev = await proxima(ps, espera_s)
            if ev is not None:
                msg = para_cliente(ev, ponto_id, tipo_ponto, sessao_id)
                if msg is not None:
                    yield _sse(msg["tipo"].split(".")[0], msg)
            if time.monotonic() - ultimo_ping >= SSE_PING_S:
                ultimo_ping = time.monotonic()
                yield ": ping\n\n"
            await asyncio.sleep(0)


@router.get("/{qr_token}/eventos")
async def eventos_do_qr(
    qr_token: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    sessao: str | None = Query(default=None, max_length=64),
) -> StreamingResponse:
    """SSE com o andamento dos pedidos e chamados do ponto. Balcão/totem:
    `?sessao=<sessao_token>` (o EventSource não envia headers)."""
    loja, ponto = await _resolver_qr(db, qr_token)
    await limitar(f"sse:ip:{_ip(request)}", 30)
    s = await _sessao_visivel(db, ponto, sessao)
    loja_id, ponto_id, tipo, sessao_id = loja.id, ponto.id, ponto.tipo, (s.id if s else None)
    await db.close()  # conexão longa: não segura conexão do banco
    return StreamingResponse(
        fluxo_cliente(request, loja_id, ponto_id, tipo, sessao_id, duracao_max_s=SSE_DURACAO_MAX_S),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
