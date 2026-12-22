"""Fidelidade com cashback: identificar o cliente pelo celular, creditar ao
fechar a conta, resgatar como desconto no caixa e expirar saldo parado."""

import re
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import ClienteFidelidade, Loja, MovimentoFidelidade, Sessao
from app.schemas.comum import arredondar

ZERO = Decimal("0.00")
PADRAO: dict[str, Any] = {
    "ativo": False,
    "pct": "5.00",  # % do consumo que vira cashback
    "validade_dias": 90,  # saldo sem compra nesse prazo expira (0 = nunca)
    "resgate_minimo": "5.00",  # saldo mínimo para usar
    "indicacao_bonus": "0.00",  # bônus para quem indicou, no 1º pedido do amigo
}
# Sem 0/O, 1/I/L: o código é lido em voz alta e digitado no celular.
ALFABETO_CODIGO = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def config_fidelidade(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("fidelidade") or {})}


def ativa(loja: Loja) -> bool:
    return bool(config_fidelidade(loja)["ativo"])


def bonus_indicacao(loja: Loja) -> Decimal:
    return Decimal(str(config_fidelidade(loja).get("indicacao_bonus") or "0"))


def publico(loja: Loja) -> dict[str, Any] | None:
    c = config_fidelidade(loja)
    if not c["ativo"]:
        return None
    return {
        "indicacao_bonus": str(bonus_indicacao(loja)),
        "pct": str(c["pct"]),
        "validade_dias": c["validade_dias"],
        "resgate_minimo": str(c["resgate_minimo"]),
        # Com o cupom de aniversário ligado, o cadastro pede a data (opcional).
        "aniversario": bool((loja.config or {}).get("aniversario", {}).get("ativo")),
    }


def normalizar_telefone(t: str) -> str:
    d = re.sub(r"\D", "", t or "")
    if d.startswith("55") and len(d) in (12, 13):
        d = d[2:]
    if len(d) not in (10, 11):
        raise ErroApi("telefone_invalido", "Informe o celular com DDD.", 422)
    return d


def mascarar(telefone: str) -> str:
    return f"({telefone[:2]}) •••••-{telefone[-4:]}"


def _mov(
    c: ClienteFidelidade,
    tipo: str,
    valor: Decimal,
    sessao_id: uuid.UUID | None = None,
    usuario_id: uuid.UUID | None = None,
) -> MovimentoFidelidade:
    c.saldo = c.saldo + valor
    return MovimentoFidelidade(
        loja_id=c.loja_id,
        cliente_id=c.id,
        tipo=tipo,
        valor=valor,
        saldo_apos=c.saldo,
        sessao_id=sessao_id,
        usuario_id=usuario_id,
    )


async def _cliente(
    db: AsyncSession, loja_id: uuid.UUID, cliente_id: uuid.UUID | None, travar: bool = False
) -> ClienteFidelidade | None:
    if cliente_id is None:
        return None
    q = select(ClienteFidelidade).where(
        ClienteFidelidade.loja_id == loja_id, ClienteFidelidade.id == cliente_id
    )
    return await db.scalar(q.with_for_update() if travar else q)


async def _novo_codigo(db: AsyncSession, loja_id: uuid.UUID) -> str:
    for _ in range(10):
        codigo = "".join(secrets.choice(ALFABETO_CODIGO) for _ in range(6))
        existe = await db.scalar(
            select(ClienteFidelidade.id).where(
                ClienteFidelidade.loja_id == loja_id, ClienteFidelidade.codigo_indicacao == codigo
            )
        )
        if existe is None:
            return codigo
    raise ErroApi("erro_interno", "Não foi possível gerar o código. Tente de novo.", 500)


def normalizar_codigo(codigo: str | None) -> str | None:
    c = re.sub(r"[^A-Za-z0-9]", "", codigo or "").upper()
    return c or None


async def identificar(
    db: AsyncSession,
    loja: Loja,
    sessao: Sessao,
    telefone: str,
    nome: str | None,
    nascimento: date | None = None,
    codigo_indicacao: str | None = None,
) -> ClienteFidelidade:
    """Liga a conta ao cliente do celular (cria o cadastro na primeira vez).
    Na primeira vez, o código de um amigo liga o cliente a quem indicou."""
    if not ativa(loja):
        raise ErroApi("fidelidade_desligada", "Esta loja não tem programa de fidelidade.", 409)
    tel = normalizar_telefone(telefone)
    c = await db.scalar(
        select(ClienteFidelidade).where(
            ClienteFidelidade.loja_id == loja.id, ClienteFidelidade.telefone == tel
        )
    )
    if c is None:
        indicador = None
        codigo = normalizar_codigo(codigo_indicacao)
        if codigo:
            indicador = await db.scalar(
                select(ClienteFidelidade).where(
                    ClienteFidelidade.loja_id == loja.id,
                    ClienteFidelidade.codigo_indicacao == codigo,
                )
            )
            if indicador is None:
                raise ErroApi(
                    "codigo_indicacao_invalido", "Não achei esse código de indicação.", 422
                )
        c = ClienteFidelidade(
            loja_id=loja.id,
            telefone=tel,
            nome=(nome or "").strip() or None,
            nascimento=nascimento,
            codigo_indicacao=await _novo_codigo(db, loja.id),
            indicado_por_id=indicador.id if indicador else None,
        )
        db.add(c)
        await db.flush()
    else:
        if nome and not c.nome:
            c.nome = nome.strip()[:60]
        # A data só entra uma vez pelo cliente; corrigir é com a loja.
        if nascimento and c.nascimento is None:
            c.nascimento = nascimento
    if sessao.cliente_fidelidade_id not in (None, c.id) and sessao.cashback_usado > 0:
        raise ErroApi(
            "cashback_em_uso",
            "Esta conta já usou o cashback de outro cliente. Peça ao caixa para desfazer.",
            409,
        )
    sessao.cliente_fidelidade_id = c.id
    return c


async def resumo(db: AsyncSession, loja: Loja, sessao: Sessao) -> dict[str, Any] | None:
    """O que a conta mostra: cliente (mascarado), saldo e cashback previsto."""
    if not sessao.cliente_fidelidade_id:
        return None
    c = await _cliente(db, loja.id, sessao.cliente_fidelidade_id)
    if c is None:
        return None
    cfg = config_fidelidade(loja)
    return {
        "telefone": mascarar(c.telefone),
        "nome": c.nome,
        "saldo": str(c.saldo),
        "previsto": str(credito_da_sessao(cfg, sessao)) if ativa(loja) else "0.00",
        "pode_usar": ativa(loja) and c.saldo >= Decimal(str(cfg["resgate_minimo"])),
        # Indique um amigo: o código só aparece com o bônus ligado.
        "codigo_indicacao": c.codigo_indicacao if bonus_indicacao(loja) > 0 else None,
        "indicacao_bonus": str(bonus_indicacao(loja)),
    }


def credito_da_sessao(cfg: dict[str, Any], sessao: Sessao) -> Decimal:
    """Cashback sobre o consumo e o rodízio (sem taxas e couvert), depois de
    descontos e do cashback usado."""
    consumo = sessao.subtotal + (sessao.rodizio_valor or ZERO)
    base = max(ZERO, consumo - sessao.desconto - sessao.cashback_usado)
    return arredondar(base * Decimal(str(cfg["pct"])) / 100)


async def _pagar_indicacao(db: AsyncSession, loja: Loja, sessao: Sessao) -> Decimal:
    """Primeira conta fechada de um cliente indicado: quem indicou ganha o bônus
    (uma vez só por indicado)."""
    bonus = bonus_indicacao(loja)
    if bonus <= 0 or sessao.subtotal + sessao.rodizio_valor <= 0:
        return ZERO
    c = await _cliente(db, loja.id, sessao.cliente_fidelidade_id, travar=True)
    if c is None or c.indicado_por_id is None or c.indicacao_creditada_em is not None:
        return ZERO
    indicador = await _cliente(db, loja.id, c.indicado_por_id, travar=True)
    c.indicacao_creditada_em = datetime.now(UTC)
    if indicador is None:
        return ZERO
    db.add(_mov(indicador, "indicacao", bonus, sessao.id))
    indicador.ultimo_credito_em = datetime.now(UTC)
    return bonus


async def desfazer_credito(db: AsyncSession, loja: Loja, sessao: Sessao) -> None:
    """Conta reaberta: tira o cashback ganho nela. Um novo fechamento credita de novo."""
    credito = await db.scalar(
        select(MovimentoFidelidade).where(
            MovimentoFidelidade.loja_id == loja.id,
            MovimentoFidelidade.sessao_id == sessao.id,
            MovimentoFidelidade.tipo == "credito",
        )
    )
    if credito is None:
        return
    c = await _cliente(db, loja.id, credito.cliente_id, travar=True)
    if c is not None:
        if c.saldo < credito.valor:
            raise ErroApi(
                "cashback_usado",
                "O cliente já usou o cashback desta conta. Lance a diferença em uma conta nova.",
                409,
            )
        db.add(_mov(c, "estorno", -credito.valor, sessao.id))
    credito.sessao_id = None  # libera o crédito único por conta


async def creditar(db: AsyncSession, loja: Loja, sessao: Sessao) -> Decimal:
    """No fechamento da conta. Uma vez por conta (índice único)."""
    if not sessao.cliente_fidelidade_id or not ativa(loja):
        return ZERO
    await _pagar_indicacao(db, loja, sessao)
    valor = credito_da_sessao(config_fidelidade(loja), sessao)
    if valor <= 0:
        return ZERO
    c = await _cliente(db, loja.id, sessao.cliente_fidelidade_id, travar=True)
    if c is None:
        return ZERO
    ja = await db.scalar(
        select(MovimentoFidelidade.id).where(
            MovimentoFidelidade.loja_id == loja.id,
            MovimentoFidelidade.sessao_id == sessao.id,
            MovimentoFidelidade.tipo == "credito",
        )
    )
    if ja:
        return ZERO
    db.add(_mov(c, "credito", valor, sessao.id))
    c.ultimo_credito_em = datetime.now(UTC)
    return valor


async def resgatar(
    db: AsyncSession, loja: Loja, sessao: Sessao, valor: Decimal, usuario_id: uuid.UUID
) -> ClienteFidelidade:
    """Usa o saldo como desconto nesta conta (o caixa chama `_recalcular` depois)."""
    if not ativa(loja):
        raise ErroApi("fidelidade_desligada", "Esta loja não tem programa de fidelidade.", 409)
    c = await _cliente(db, loja.id, sessao.cliente_fidelidade_id, travar=True)
    if c is None:
        raise ErroApi("sem_cliente", "Identifique o cliente pelo celular antes.", 409)
    minimo = Decimal(str(config_fidelidade(loja)["resgate_minimo"]))
    if c.saldo < minimo:
        raise ErroApi(
            "saldo_insuficiente",
            f"O cashback pode ser usado a partir de R$ {minimo:.2f}".replace(".", ",") + ".",
            409,
        )
    if valor <= 0 or valor > c.saldo:
        raise ErroApi(
            "saldo_insuficiente", "O cliente não tem esse saldo.", 409, {"saldo": str(c.saldo)}
        )
    falta = max(ZERO, sessao.total - sessao.total_pago)
    if valor > falta:
        raise ErroApi(
            "valor_maior_que_pendente",
            "O cashback não pode passar do que falta pagar.",
            422,
            {"pendente": str(falta)},
        )
    db.add(_mov(c, "resgate", -valor, sessao.id, usuario_id))
    sessao.cashback_usado = sessao.cashback_usado + valor
    return c


async def desfazer_resgate(
    db: AsyncSession, loja: Loja, sessao: Sessao, usuario_id: uuid.UUID
) -> None:
    if sessao.cashback_usado <= 0:
        raise ErroApi("sem_resgate", "Esta conta não usou cashback.", 409)
    c = await _cliente(db, loja.id, sessao.cliente_fidelidade_id, travar=True)
    if c is not None:
        db.add(_mov(c, "estorno", sessao.cashback_usado, sessao.id, usuario_id))
    sessao.cashback_usado = ZERO


async def expirar(db: AsyncSession, loja: Loja, agora: datetime) -> int:
    """Saldo sem compra há `validade_dias` expira. Devolve quantos expiraram."""
    dias = int(config_fidelidade(loja)["validade_dias"] or 0)
    if dias <= 0:
        return 0
    limite = agora - timedelta(days=dias)
    clientes = list(
        await db.scalars(
            select(ClienteFidelidade)
            .where(
                ClienteFidelidade.loja_id == loja.id,
                ClienteFidelidade.saldo > 0,
                ClienteFidelidade.ultimo_credito_em < limite,
            )
            .with_for_update(skip_locked=True)
        )
    )
    for c in clientes:
        db.add(_mov(c, "expiracao", -c.saldo))
    return len(clientes)


async def sessoes_sem_cliente(db: AsyncSession, cliente_id: uuid.UUID) -> None:
    """LGPD: ao apagar o cliente, as contas perdem o vínculo (o FK faz o resto)."""
    await db.execute(
        update(Sessao)
        .where(Sessao.cliente_fidelidade_id == cliente_id)
        .values(cliente_fidelidade_id=None)
        .execution_options(synchronize_session=False)
    )
