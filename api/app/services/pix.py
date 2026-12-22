"""Pix (seção 9): cobrança, confirmação, conciliação, cancelamento.

Modos por loja (`loja.config["pix"]["modo"]`):
- `desligado`: sem Pix pelo sistema (o caixa ainda pode registrar Pix à mão);
- `estatico`: BR Code com chave e valor, confirmação **manual** pelo caixa;
- `psp`: cobrança dinâmica no provedor (`psp`: fake | efi), confirmação
  **só** por webhook ou consulta ao PSP, nunca pelo navegador.
"""

import base64
import io
import logging
import secrets
import string
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import qrcode
from qrcode.constants import ERROR_CORRECT_M
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import Loja, Pagamento, Pedido, PedidoItem, Sessao
from app.services import agendamento
from app.services.cifra import decifrar
from app.services.eventos import publicar, registrar
from app.services.pagamento.base import ErroPsp, PixProvider
from app.services.pagamento.brcode import brcode_estatico
from app.services.pagamento.efi import EfiPixProvider
from app.services.pagamento.fake import FakePixProvider

log = logging.getLogger("app.pix")

EXPIRA_S = 600  # 10 minutos
MODOS = ("desligado", "estatico", "psp")
PROVEDORES: dict[str, Callable[[dict[str, Any]], PixProvider]] = {
    "fake": FakePixProvider,
    "efi": EfiPixProvider,
}
NOME_PSP = {"fake": "PSP de teste", "efi": "Efí"}
_ALFANUM = string.ascii_letters + string.digits


def gerar_txid(tamanho: int = 32) -> str:
    """txid alfanumérico gerado pela API (Pix Cob: 26 a 35 caracteres)."""
    return "".join(secrets.choice(_ALFANUM) for _ in range(tamanho))


def config_pix(loja: Loja) -> dict[str, Any]:
    cfg = dict((loja.config or {}).get("pix") or {})
    cfg.setdefault("modo", "desligado")
    cfg.setdefault("psp", get_settings().pix_provider_padrao)
    return cfg


def pix_ativo(loja: Loja) -> bool:
    cfg = config_pix(loja)
    if cfg["modo"] == "estatico":
        return bool(cfg.get("chave"))
    return cfg["modo"] == "psp"


def provider_da_loja(loja: Loja) -> PixProvider:
    cfg = config_pix(loja)
    fabrica = PROVEDORES.get(cfg["psp"])
    if fabrica is None:
        raise ErroApi("psp_desconhecido", "Provedor Pix não suportado.", 409)
    return fabrica(decifrar(cfg.get("credenciais")))


def qr_base64(conteudo: str) -> str:
    qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=8, border=2)
    qr.add_data(conteudo)
    qr.make(fit=True)
    buf = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def erro_psp(e: ErroPsp) -> ErroApi:
    return ErroApi("psp_indisponivel", str(e) or "O provedor Pix não respondeu.", 502)


def pix_saida(p: Pagamento, simulavel: bool = False) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "metodo": p.metodo,
        "valor": str(p.valor),
        "status": p.status,
        "modo": "estatico" if p.psp == "estatico" else "psp",
        "copia_cola": p.copia_cola if p.status == "pendente" else None,
        "qr_base64": p.qr_base64 if p.status == "pendente" else None,
        "expira_em": p.expira_em.isoformat() if p.expira_em else None,
        "pago_em": p.pago_em.isoformat() if p.pago_em else None,
        "pedido_id": str(p.pedido_id) if p.pedido_id else None,
        "descricao": p.descricao,
        # Só em APP_ENV=dev e PSP de teste: botão "simular pagamento".
        "simulavel": simulavel and p.psp == "fake" and p.status == "pendente",
    }


async def _avisar(loja_id: uuid.UUID, sessao: Sessao, pag: Pagamento) -> None:
    await publicar(
        loja_id,
        "pagamento.atualizado",
        sessao_id=sessao.id,
        ponto_id=sessao.ponto_id,
        pagamento_id=pag.id,
        status=pag.status,
    )


# --- Criar ---------------------------------------------------------------------------


async def criar_pix(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao: Sessao,
    valor: Decimal,
    metodo: str,
    turno_id: uuid.UUID | None = None,
    pedido_id: uuid.UUID | None = None,
    usuario_id: uuid.UUID | None = None,
    descricao: str | None = None,
) -> Pagamento:
    """Cria a cobrança. Reaproveita uma pendente ainda válida do mesmo valor e
    origem (duplo toque não gera duas); outras pendentes da mesma origem nesta
    conta são canceladas, para o cliente não pagar duas vezes."""
    from app.services.caixa import pendente, recalcular_pago

    cfg = config_pix(loja)
    if not pix_ativo(loja):
        raise ErroApi("pix_desligado", "Esta loja não recebe Pix pelo sistema.", 409)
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
                Pagamento.metodo == metodo,
                Pagamento.status == "pendente",
            )
            .with_for_update()
        )
    )
    for p in ativos:
        if p.valor == valor and p.pedido_id == pedido_id and p.expira_em and p.expira_em > agora:
            return p
    for p in ativos:
        await _cancelar(db, loja, p)

    if cfg["modo"] == "estatico":
        txid = gerar_txid(25)  # BR Code estático aceita até 25
        psp = "estatico"
        copia = brcode_estatico(
            chave=cfg["chave"],
            nome=cfg.get("nome_recebedor") or loja.nome,
            cidade=cfg.get("cidade") or "BRASIL",
            valor=valor,
            txid=txid,
        )
        expira_em = agora + timedelta(seconds=EXPIRA_S)
    else:
        provider = provider_da_loja(loja)
        psp = provider.nome
        txid = gerar_txid(32)
        try:
            cob = await provider.criar_cobranca(
                valor, txid, EXPIRA_S, descricao or f"{loja.nome} - conta"
            )
        except ErroPsp as e:
            raise erro_psp(e) from None
        copia, expira_em = cob.copia_cola, cob.expira_em

    pag = Pagamento(
        loja_id=loja.id,
        sessao_id=sessao.id,
        pedido_id=pedido_id,
        turno_id=turno_id,
        metodo=metodo,
        valor=valor,
        status="pendente",
        psp=psp,
        txid=txid,
        copia_cola=copia,
        qr_base64=qr_base64(copia),
        expira_em=expira_em,
        descricao=descricao,
        registrado_por=usuario_id,
    )
    db.add(pag)
    await db.flush()
    registrar(
        db,
        loja.id,
        "pix.criado",
        ref_tabela="pagamento",
        ref_id=pag.id,
        usuario_id=usuario_id,
        dados={"psp": psp, "txid": txid, "valor": str(valor), "metodo": metodo},
    )
    await db.commit()
    await _avisar(loja.id, sessao, pag)
    return pag


# --- Confirmar ----------------------------------------------------------------------------


async def _sessao(db: AsyncSession, pag: Pagamento) -> Sessao:
    return await db.scalar(
        select(Sessao)
        .where(Sessao.loja_id == pag.loja_id, Sessao.id == pag.sessao_id)
        .with_for_update()
    )


async def _liberar_pedido(
    db: AsyncSession, loja: Loja, pedido_id: uuid.UUID, agora: datetime
) -> Pedido | None:
    """Pagamento antecipado: Pix pago libera o pedido para a produção."""
    pedido = await db.scalar(select(Pedido).where(Pedido.id == pedido_id).with_for_update())
    if pedido is None or pedido.status != "aguardando_pagamento":
        return None
    setores = list(
        await db.scalars(
            select(PedidoItem.setor_preparo).where(
                PedidoItem.loja_id == pedido.loja_id,
                PedidoItem.pedido_id == pedido.id,
                PedidoItem.status == "normal",
            )
        )
    )
    from app.services.pedido import liberar

    sessao = await db.get(Sessao, pedido.sessao_id)
    marcado = sessao is not None and agendamento.agendado(sessao)
    liberar(pedido, loja, setores, agora, agendado=marcado)
    pedido.confirmado_em = agora
    return pedido


async def confirmar(
    db: AsyncSession,
    *,
    loja: Loja,
    pag: Pagamento,
    pago_em: datetime | None = None,
    payload: dict[str, Any] | None = None,
    usuario_id: uuid.UUID | None = None,
) -> bool:
    """Marca como pago (idempotente por txid). Devolve False se já estava pago."""
    from app.services.caixa import recalcular_pago
    from app.services.pedido import avisar_pedido

    await db.refresh(pag, with_for_update=True)
    if pag.status == "pago":
        return False
    if pag.status not in ("pendente", "expirado"):
        log.warning("pix_confirmacao_ignorada", extra={"txid": pag.txid, "status": pag.status})
        return False
    agora = datetime.now(UTC)
    tarde = pag.status == "expirado"
    pag.status = "pago"
    pag.pago_em = pago_em or agora
    if payload is not None:
        pag.payload_webhook = payload
    sessao = await _sessao(db, pag)
    await db.flush()
    await recalcular_pago(db, sessao)
    sessao.ultimo_movimento_em = agora
    pedido = await _liberar_pedido(db, loja, pag.pedido_id, agora) if pag.pedido_id else None
    registrar(
        db,
        loja.id,
        "cartao.pago" if pag.metodo == "cartao_online" else "pix.pago",
        ref_tabela="pagamento",
        ref_id=pag.id,
        usuario_id=usuario_id,
        dados={
            "txid": pag.txid,
            "valor": str(pag.valor),
            "psp": pag.psp,
            "manual": usuario_id is not None,
            "apos_expirar": tarde,
        },
    )
    await db.commit()
    await _avisar(loja.id, sessao, pag)
    await publicar(loja.id, "sessao.atualizada", sessao_id=sessao.id, ponto_id=sessao.ponto_id)
    if pedido is not None:
        await avisar_pedido(pedido, sessao.ponto_id, "pedido.atualizado")
    from app.services.caixa import fechar_se_paga

    await fechar_se_paga(db, loja, sessao.id)
    return True


async def processar_txid(db: AsyncSession, loja: Loja, txid: str) -> str:
    """Consulta o PSP e aplica o resultado. Usado pelo webhook, pela conciliação
    e pela consulta manual do caixa. Devolve o status do pagamento."""
    pag = await db.scalar(
        select(Pagamento).where(Pagamento.loja_id == loja.id, Pagamento.txid == txid)
    )
    if pag is None:
        from app.services import vales

        return await vales.processar_txid(db, loja, txid) or "desconhecido"
    if pag.psp in (None, "estatico") or pag.metodo == "cartao_online":
        return "desconhecido"
    if pag.status == "pago":
        return "pago"
    try:
        consulta = await provider_da_loja(loja).consultar(txid)
    except ErroPsp as e:
        log.warning("pix_consulta_falhou", extra={"txid": txid, "erro": str(e)})
        return pag.status
    if consulta.status == "paga":
        await confirmar(db, loja=loja, pag=pag, pago_em=consulta.pago_em, payload=consulta.bruto)
        return "pago"
    if consulta.status == "removida" and pag.status == "pendente":
        pag.status = "expirado"
        await db.commit()
        await _avisar(loja.id, await _sessao(db, pag), pag)
        await db.commit()
        return "expirado"
    if (
        consulta.status == "ativa"
        and pag.expira_em
        and pag.expira_em < datetime.now(UTC) - timedelta(minutes=1)
    ):
        pag.status = "expirado"
        await db.commit()
        await _avisar(loja.id, await _sessao(db, pag), pag)
        await db.commit()
        return "expirado"
    return pag.status


async def conciliar(db: AsyncSession, loja: Loja) -> dict[str, int]:
    """Job a cada 2 min: consulta as cobranças pendentes no PSP; Pix estático
    vencido passa a `expirado` (o caixa ainda pode confirmá-lo à mão)."""
    totais = {"pagos": 0, "expirados": 0}
    pendentes = list(
        await db.scalars(
            select(Pagamento).where(
                Pagamento.loja_id == loja.id,
                Pagamento.status == "pendente",
                Pagamento.txid.is_not(None),
                Pagamento.metodo != "cartao_online",  # tem conciliação própria
            )
        )
    )
    agora = datetime.now(UTC)
    for pag in pendentes:
        if pag.psp == "estatico":
            if pag.expira_em and pag.expira_em < agora:
                pag.status = "expirado"
                await db.commit()
                await _avisar(loja.id, await _sessao(db, pag), pag)
                await db.commit()
                totais["expirados"] += 1
            continue
        status = await processar_txid(db, loja, pag.txid)
        if status == "pago":
            totais["pagos"] += 1
        elif status == "expirado":
            totais["expirados"] += 1
    return totais


# --- Cancelar ------------------------------------------------------------------------------


async def _cancelar(db: AsyncSession, loja: Loja, pag: Pagamento) -> None:
    """Pendente → expirado. No PSP, remove a cobrança (melhor esforço: se o
    cliente pagar mesmo assim, a conciliação registra o pagamento)."""
    pag.status = "expirado"
    if pag.psp not in (None, "estatico") and pag.metodo != "cartao_online":
        try:
            await provider_da_loja(loja).cancelar(pag.txid)
        except (ErroPsp, ErroApi) as e:
            log.warning("pix_cancelar_falhou", extra={"txid": pag.txid, "erro": str(e)})


async def cancelar_pix(
    db: AsyncSession, *, loja: Loja, pag: Pagamento, usuario_id: uuid.UUID | None
) -> Pagamento:
    await db.refresh(pag, with_for_update=True)
    if pag.status != "pendente":
        raise ErroApi("pix_nao_pendente", "Este Pix não está aguardando pagamento.", 409)
    await _cancelar(db, loja, pag)
    registrar(
        db,
        loja.id,
        "pix.cancelado",
        ref_tabela="pagamento",
        ref_id=pag.id,
        usuario_id=usuario_id,
        dados={"txid": pag.txid},
    )
    sessao = await _sessao(db, pag)
    await db.commit()
    await _avisar(loja.id, sessao, pag)
    return pag


async def cancelar_pendentes_da_sessao(db: AsyncSession, loja: Loja, sessao: Sessao) -> None:
    for pag in await db.scalars(
        select(Pagamento).where(
            Pagamento.loja_id == loja.id,
            Pagamento.sessao_id == sessao.id,
            Pagamento.status == "pendente",
        )
    ):
        await _cancelar(db, loja, pag)
