"""Regra 6.1: sessões paradas e LGPD (nome apagado 30 dias após fechar)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import update

from app.models import Pedido, Sessao
from app.services.sessao import expirar_sessoes_inativas
from app.worker import expirar_sessoes
from tests.fabrica import criar_loja, criar_ponto


async def _sessao(db, loja, ponto, **extra):  # type: ignore[no-untyped-def]
    import secrets

    s = Sessao(loja_id=loja.id, ponto_id=ponto.id, token_acesso=secrets.token_urlsafe(24), **extra)
    db.add(s)
    await db.commit()
    return s


async def _pedido(db, loja, sessao, status="recebido"):  # type: ignore[no-untyped-def]
    import uuid

    p = Pedido(
        loja_id=loja.id,
        sessao_id=sessao.id,
        data_ref=datetime.now(UTC).date(),
        numero=1 + int(uuid.uuid4().int % 10000),
        origem="qr",
        status=status,
        total=Decimal("10.00"),
        idempotency_key=uuid.uuid4().hex,
    )
    db.add(p)
    await db.commit()


async def test_expiracao(db):
    loja = await criar_loja(db)
    ponto = await criar_ponto(db, loja)
    agora = datetime.now(UTC)
    velho = agora - timedelta(hours=7)

    vazia = await _sessao(db, loja, ponto, ultimo_movimento_em=velho)
    so_cancelado = await _sessao(db, loja, ponto, ultimo_movimento_em=velho)
    await _pedido(db, loja, so_cancelado, "cancelado")
    devendo = await _sessao(
        db, loja, ponto, ultimo_movimento_em=velho, total=Decimal("30"), total_pago=Decimal("0")
    )
    await _pedido(db, loja, devendo)
    recente = await _sessao(db, loja, ponto, ultimo_movimento_em=agora - timedelta(hours=1))
    fechada = await _sessao(
        db,
        loja,
        ponto,
        status="fechada",
        nome_cliente="Ana",
        fechada_em=agora - timedelta(days=31),
    )
    fechada_recente = await _sessao(
        db, loja, ponto, status="fechada", nome_cliente="Bia", fechada_em=agora - timedelta(days=2)
    )

    r = await expirar_sessoes_inativas(db, loja, agora)
    await db.commit()
    assert r == {"canceladas": 2, "sinalizadas": 1, "nomes_apagados": 1}
    for s in (vazia, so_cancelado, devendo, recente, fechada, fechada_recente):
        await db.refresh(s)
    assert (vazia.status, so_cancelado.status) == ("cancelada", "cancelada")
    assert devendo.status == "aberta" and devendo.alerta_inatividade_em is not None
    assert recente.status == "aberta" and recente.alerta_inatividade_em is None
    assert fechada.nome_cliente is None and fechada_recente.nome_cliente == "Bia"

    # Sinaliza uma vez só.
    assert (await expirar_sessoes_inativas(db, loja, agora))["sinalizadas"] == 0


async def test_horas_configuraveis_e_isolamento(db):
    loja = await criar_loja(db)
    loja.config = {**loja.config, "sessao_inatividade_horas": 2}
    outra = await criar_loja(db)
    await db.commit()
    s1 = await _sessao(db, loja, await criar_ponto(db, loja))
    s2 = await _sessao(db, outra, await criar_ponto(db, outra))
    tres_horas = datetime.now(UTC) - timedelta(hours=3)
    await db.execute(update(Sessao).values(ultimo_movimento_em=tres_horas))
    await db.commit()

    await expirar_sessoes_inativas(db, loja, datetime.now(UTC))
    await db.commit()
    await db.refresh(s1)
    await db.refresh(s2)
    assert s1.status == "cancelada" and s2.status == "aberta"  # outra loja: padrão 6 h


async def test_job_do_worker_percorre_lojas(db):
    lojas = [await criar_loja(db) for _ in range(2)]
    for loja in lojas:
        await _sessao(
            db,
            loja,
            await criar_ponto(db, loja),
            ultimo_movimento_em=datetime.now(UTC) - timedelta(hours=8),
        )
    r = await expirar_sessoes({})
    assert r["canceladas"] == 2
