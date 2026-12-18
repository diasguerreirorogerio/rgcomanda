"""TEF: cobrar na maquininha integrada direto da tela do caixa.

Modos por loja (`loja.config["tef"]["modo"]`):
- "desligado": o caixa só registra o cartão, como antes;
- "fake": aprova na hora (para treinar e testar);
- "agente": um programa no computador do caixa (o agente TEF, ligado ao
  pinpad pelo SiTef, PayGo, Multiplus ou outro) busca as cobranças em
  `/api/tef/agente/proxima` e devolve o resultado. O token do agente é
  gerado no admin e só aparece uma vez.

Aprovada, a transação vira um pagamento da conta (crédito ou débito) no
turno do caixa que cobrou. Negada ou cancelada, nada muda na conta.
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, Pagamento, Sessao, TransacaoTef
from app.services import caixa
from app.services.atendimento import avisar_sessao, exigir_ativa
from app.services.eventos import publicar, registrar

PREFIXO_TOKEN = "rgt_"
EM_ANDAMENTO = ("pendente", "processando")
# Cobrança que o agente não pegou nesse tempo é dada como perdida.
VALIDADE_PENDENTE = timedelta(minutes=3)


def config_tef(loja: Loja) -> dict[str, Any]:
    padrao = {"modo": "desligado", "parcelas_max": 12, "token_hash": None}
    return {**padrao, **((loja.config or {}).get("tef") or {})}


def ativo(loja: Loja) -> bool:
    return config_tef(loja)["modo"] != "desligado"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def novo_token() -> str:
    return PREFIXO_TOKEN + secrets.token_urlsafe(32)


async def _travar(db: AsyncSession, loja_id: uuid.UUID, tx_id: uuid.UUID) -> TransacaoTef:
    tx = await db.scalar(
        select(TransacaoTef)
        .where(TransacaoTef.loja_id == loja_id, TransacaoTef.id == tx_id)
        .with_for_update()
    )
    if tx is None:
        raise ErroApi("nao_encontrado", "Cobrança não encontrada.", 404)
    return tx


async def iniciar(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao_id: uuid.UUID,
    metodo: str,
    valor: Decimal,
    parcelas: int,
    usuario_id: uuid.UUID,
) -> TransacaoTef:
    cfg = config_tef(loja)
    if cfg["modo"] == "desligado":
        raise ErroApi("tef_desligado", "A maquininha integrada não está ligada.", 409)
    if metodo not in ("credito", "debito"):
        raise ErroApi("metodo_invalido", "Escolha crédito ou débito.", 422)
    if metodo == "debito" and parcelas != 1:
        raise ErroApi("parcelas_invalidas", "Débito é sempre à vista.", 422)
    if parcelas < 1 or parcelas > int(cfg["parcelas_max"]):
        raise ErroApi("parcelas_invalidas", "Número de parcelas fora do permitido.", 422)
    if valor <= 0:
        raise ErroApi("valor_invalido", "Informe um valor maior que zero.", 422)
    turno = await caixa.exigir_turno(db, loja.id, usuario_id)
    sessao = await caixa._travar_sessao(db, loja.id, sessao_id)
    exigir_ativa(sessao)
    await caixa._recalcular(db, loja, sessao)
    falta = caixa.pendente(sessao)
    if valor > falta:
        raise ErroApi(
            "valor_maior_que_pendente",
            "O valor passa do que falta pagar.",
            422,
            {"pendente": str(falta)},
        )
    andamento = await db.scalar(
        select(TransacaoTef.id).where(
            TransacaoTef.loja_id == loja.id,
            TransacaoTef.sessao_id == sessao.id,
            TransacaoTef.status.in_(EM_ANDAMENTO),
        )
    )
    if andamento is not None:
        raise ErroApi("tef_em_andamento", "Já há uma cobrança na maquininha para esta conta.", 409)
    tx = TransacaoTef(
        loja_id=loja.id,
        sessao_id=sessao.id,
        turno_id=turno.id,
        provedor=cfg["modo"],
        metodo=metodo,
        valor=valor,
        parcelas=parcelas,
        status="pendente",
        registrado_por=usuario_id,
    )
    db.add(tx)
    await db.flush()
    registrar(
        db,
        loja.id,
        "tef.iniciada",
        ref_tabela="transacao_tef",
        ref_id=tx.id,
        usuario_id=usuario_id,
        dados={"sessao_id": str(sessao.id), "valor": str(valor), "metodo": metodo},
    )
    if cfg["modo"] == "fake":
        final = str(int(hashlib.sha256(str(tx.id).encode()).hexdigest(), 16))
        await concluir(
            db,
            loja,
            tx,
            aprovada=True,
            nsu=final[:9],
            autorizacao=final[9:15],
            bandeira="TESTE",
            mensagem="Aprovada (maquininha de teste)",
        )
        return tx
    await db.commit()
    await publicar(loja.id, "tef.nova", id=tx.id)
    return tx


async def concluir(
    db: AsyncSession,
    loja: Loja,
    tx: TransacaoTef,
    *,
    aprovada: bool,
    nsu: str | None = None,
    autorizacao: str | None = None,
    bandeira: str | None = None,
    mensagem: str | None = None,
    comprovante: str | None = None,
) -> TransacaoTef:
    """Resultado da maquininha. Aprovada: lança o pagamento na conta."""
    if tx.status not in EM_ANDAMENTO:
        raise ErroApi("tef_finalizada", "Esta cobrança já foi finalizada.", 409)
    tx.nsu, tx.autorizacao, tx.bandeira = nsu, autorizacao, bandeira
    tx.mensagem = (mensagem or "")[:300] or None
    tx.comprovante = comprovante
    sessao: Sessao | None = None
    if aprovada:
        sessao = await caixa._travar_sessao(db, loja.id, tx.sessao_id)
        agora = datetime.now(UTC)
        parcelas = f" em {tx.parcelas}x" if tx.parcelas > 1 else ""
        pag = Pagamento(
            loja_id=loja.id,
            sessao_id=sessao.id,
            turno_id=tx.turno_id,
            metodo=tx.metodo,
            valor=tx.valor,
            troco=Decimal("0.00"),
            status="pago",
            pago_em=agora,
            descricao=(
                f"Maquininha{parcelas}: {bandeira or 'cartão'} NSU {nsu or '-'}"
                f" aut. {autorizacao or '-'}"
            )[:200],
            registrado_por=tx.registrado_por,
        )
        db.add(pag)
        await db.flush()
        tx.pagamento_id = pag.id
        tx.status = "aprovada"
        await caixa.recalcular_pago(db, sessao)
        sessao.ultimo_movimento_em = agora
        registrar(
            db,
            loja.id,
            "pagamento.registrado",
            ref_tabela="pagamento",
            ref_id=pag.id,
            usuario_id=tx.registrado_por,
            dados={
                "sessao_id": str(sessao.id),
                "metodo": tx.metodo,
                "valor": str(tx.valor),
                "tef": str(tx.id),
            },
        )
    else:
        tx.status = "negada"
    registrar(
        db,
        loja.id,
        f"tef.{tx.status}",
        ref_tabela="transacao_tef",
        ref_id=tx.id,
        dados={"nsu": nsu, "mensagem": tx.mensagem},
    )
    await db.commit()
    await publicar(loja.id, "tef.atualizada", id=tx.id, status=tx.status)
    if sessao is not None:
        await avisar_sessao(loja.id, sessao, sessao.ponto_id)
        await caixa.fechar_se_paga(db, loja, sessao.id)
    return tx


async def cancelar(
    db: AsyncSession, loja: Loja, tx_id: uuid.UUID, usuario_id: uuid.UUID | None
) -> TransacaoTef:
    tx = await _travar(db, loja.id, tx_id)
    if tx.status == "processando":
        raise ErroApi(
            "tef_processando",
            "A maquininha já está com a cobrança. Cancele no aparelho.",
            409,
        )
    if tx.status != "pendente":
        raise ErroApi("tef_finalizada", "Esta cobrança já foi finalizada.", 409)
    tx.status = "cancelada"
    tx.mensagem = "Cancelada no caixa"
    registrar(
        db,
        loja.id,
        "tef.cancelada",
        ref_tabela="transacao_tef",
        ref_id=tx.id,
        usuario_id=usuario_id,
    )
    await db.commit()
    await publicar(loja.id, "tef.atualizada", id=tx.id, status=tx.status)
    return tx


async def proxima(db: AsyncSession, loja: Loja) -> TransacaoTef | None:
    """Agente: pega a cobrança mais antiga e marca como em processamento.
    As que passaram da validade sem ninguém pegar são canceladas."""
    agora = datetime.now(UTC)
    for velha in await db.scalars(
        select(TransacaoTef)
        .where(
            TransacaoTef.loja_id == loja.id,
            TransacaoTef.status == "pendente",
            TransacaoTef.criado_em < agora - VALIDADE_PENDENTE,
        )
        .with_for_update(skip_locked=True)
    ):
        velha.status = "cancelada"
        velha.mensagem = "A maquininha não respondeu a tempo"
    tx = await db.scalar(
        select(TransacaoTef)
        .where(TransacaoTef.loja_id == loja.id, TransacaoTef.status == "pendente")
        .order_by(TransacaoTef.criado_em)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if tx is not None:
        tx.status = "processando"
    await db.commit()
    return tx


def saida(tx: TransacaoTef) -> dict[str, Any]:
    return {
        "id": str(tx.id),
        "sessao_id": str(tx.sessao_id),
        "metodo": tx.metodo,
        "valor": str(tx.valor),
        "parcelas": tx.parcelas,
        "status": tx.status,
        "provedor": tx.provedor,
        "nsu": tx.nsu,
        "autorizacao": tx.autorizacao,
        "bandeira": tx.bandeira,
        "mensagem": tx.mensagem,
        "comprovante": tx.comprovante,
        "pagamento_id": str(tx.pagamento_id) if tx.pagamento_id else None,
        "criado_em": tx.criado_em.isoformat() if tx.criado_em else None,
    }
