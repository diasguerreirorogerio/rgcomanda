"""Fidelidade com cashback: aceite do cliente, crédito ao fechar a conta (uma
vez), resgate no caixa, desfazer, expiração, LGPD e isolamento."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClienteFidelidade, MovimentoFidelidade, Sessao
from app.services import fidelidade
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_ponto,
    criar_produto,
    criar_usuario,
    dono_logado,
    logar,
)

CFG = {"ativo": True, "pct": "10.00", "validade_dias": 30, "resgate_minimo": "5.00"}


async def _cenario(client: AsyncClient, db: AsyncSession, **cfg):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    loja.config = {**loja.config, "taxa_servico_pct": "10", "fechar_conta_paga_auto": False}
    await db.commit()
    r = await client.put("/api/admin/fidelidade", json={**CFG, **cfg}, headers=h)
    assert r.status_code == 200, r.text
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("50.00"))
    mesa = await criar_ponto(db, loja)
    cx = await criar_usuario(db, loja, "caixa", email="cx@x.com")
    hc = await logar(client, loja, cx)
    await client.post("/api/caixa/turnos", json={"valor_abertura": "0"}, headers=hc)
    return loja, h, hc, mesa, burger


async def _pedido(client, mesa, burger) -> str:  # type: ignore[no-untyped-def]
    corpo = {"itens": [{"produto_id": str(burger.id), "quantidade": "1"}]}
    r = await client.post(f"/api/publico/{mesa.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    return r.json()["sessao"]["id"]


async def _pagar_e_fechar(client, hc, sid: str) -> dict:  # type: ignore[no-untyped-def]
    conta = (await client.get(f"/api/caixa/sessoes/{sid}", headers=hc)).json()
    falta = Decimal(conta["total"]) - Decimal(conta["total_pago"])
    if falta > 0:
        r = await client.post(
            f"/api/caixa/sessoes/{sid}/pagamentos",
            json={"metodo": "credito", "valor": str(falta)},
            headers=hc,
        )
        assert r.status_code == 201, r.text
    r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=hc)
    assert r.status_code == 200, r.text
    return r.json()


async def test_cliente_entra_e_ganha_cashback(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, hc, mesa, burger = await _cenario(client, db)
    info = (await client.get(f"/api/publico/{mesa.qr_token}")).json()
    assert info["loja"]["fidelidade"]["pct"] == "10.00"
    sid = await _pedido(client, mesa, burger)

    url = f"/api/publico/{mesa.qr_token}/fidelidade"
    r = await client.post(url, json={"telefone": "(62) 99999-1234", "aceite": False})
    assert r.json()["erro"] == "aceite_obrigatorio"
    r = await client.post(url, json={"telefone": "123", "aceite": True})
    assert r.status_code == 422
    r = await client.post(
        url, json={"telefone": "+55 62 99999-1234", "nome": "Ana", "aceite": True}
    )
    assert r.status_code == 200, r.text
    f = r.json()["fidelidade"]
    assert f["telefone"] == "(62) •••••-1234" and f["saldo"] == "0.00"
    assert f["previsto"] == "5.00"  # 10% de R$ 50 (sem a taxa de serviço)

    await _pagar_e_fechar(client, hc, sid)
    c = await db.scalar(
        select(ClienteFidelidade).where(ClienteFidelidade.telefone == "62999991234")
    )
    assert c.saldo == Decimal("5.00") and c.nome == "Ana"

    # Fechar não credita duas vezes (índice único por conta).
    s = await db.get(Sessao, sid)
    assert await fidelidade.creditar(db, loja, s) == Decimal("0.00")


async def test_resgate_no_caixa(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, hc, mesa, burger = await _cenario(client, db)
    # Primeira visita: ganha R$ 5.
    sid = await _pedido(client, mesa, burger)
    await client.post(
        f"/api/caixa/sessoes/{sid}/fidelidade", json={"telefone": "62988887777"}, headers=hc
    )
    await _pagar_e_fechar(client, hc, sid)
    # Segunda visita: usa os R$ 5 no caixa.
    sid = await _pedido(client, mesa, burger)
    r = await client.post(f"/api/caixa/sessoes/{sid}/cashback", json={}, headers=hc)
    assert r.json()["erro"] == "sem_cliente"
    await client.post(
        f"/api/caixa/sessoes/{sid}/fidelidade", json={"telefone": "62988887777"}, headers=hc
    )
    r = await client.post(f"/api/caixa/sessoes/{sid}/cashback", json={"valor": "6.00"}, headers=hc)
    assert r.json()["erro"] == "saldo_insuficiente"
    r = await client.post(f"/api/caixa/sessoes/{sid}/cashback", json={}, headers=hc)
    assert r.status_code == 200, r.text
    conta = r.json()
    assert conta["cashback_usado"] == "5.00"
    assert conta["total"] == "50.00"  # 50 + 5 de taxa − 5 de cashback
    assert conta["fidelidade"]["saldo"] == "0.00"

    # Desfazer devolve o saldo.
    r = await client.delete(f"/api/caixa/sessoes/{sid}/cashback", headers=hc)
    assert r.json()["cashback_usado"] == "0.00" and r.json()["fidelidade"]["saldo"] == "5.00"
    await client.post(f"/api/caixa/sessoes/{sid}/cashback", json={}, headers=hc)
    await _pagar_e_fechar(client, hc, sid)
    c = await db.scalar(
        select(ClienteFidelidade).where(ClienteFidelidade.telefone == "62988887777")
    )
    await db.refresh(c)
    # Novo crédito sobre o consumo menos o cashback usado: 10% de 45.
    assert c.saldo == Decimal("4.50")
    tipos = [
        m.tipo
        for m in await db.scalars(
            select(MovimentoFidelidade).order_by(MovimentoFidelidade.criado_em)
        )
    ]
    assert tipos == ["credito", "resgate", "estorno", "resgate", "credito"]


async def test_saldo_abaixo_do_minimo(client: AsyncClient, db: AsyncSession) -> None:
    _, _, hc, mesa, burger = await _cenario(client, db, resgate_minimo="10.00")
    sid = await _pedido(client, mesa, burger)
    await client.post(
        f"/api/caixa/sessoes/{sid}/fidelidade", json={"telefone": "6233334444"}, headers=hc
    )
    await _pagar_e_fechar(client, hc, sid)
    sid = await _pedido(client, mesa, burger)
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/fidelidade", json={"telefone": "6233334444"}, headers=hc
    )
    assert r.json()["fidelidade"]["pode_usar"] is False
    r = await client.post(f"/api/caixa/sessoes/{sid}/cashback", json={}, headers=hc)
    assert r.json()["erro"] == "saldo_insuficiente"


async def test_expiracao_e_lgpd(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, hc, mesa, burger = await _cenario(client, db)
    sid = await _pedido(client, mesa, burger)
    await client.post(
        f"/api/caixa/sessoes/{sid}/fidelidade", json={"telefone": "62911112222"}, headers=hc
    )
    await _pagar_e_fechar(client, hc, sid)
    c = await db.scalar(select(ClienteFidelidade))
    await db.refresh(loja)  # a config foi salva pela API
    agora = datetime.now(UTC)
    assert await fidelidade.expirar(db, loja, agora) == 0
    assert await fidelidade.expirar(db, loja, agora + timedelta(days=31)) == 1
    await db.commit()
    await db.refresh(c)
    assert c.saldo == Decimal("0.00")

    lista = (await client.get("/api/admin/fidelidade/clientes?busca=1111", headers=h)).json()
    assert lista[0]["telefone"] == "62911112222"
    movs = (await client.get(f"/api/admin/fidelidade/clientes/{c.id}/movimentos", headers=h)).json()
    assert [m["tipo"] for m in movs] == ["expiracao", "credito"]
    r = await client.delete(f"/api/admin/fidelidade/clientes/{c.id}", headers=h)
    assert r.status_code == 204
    assert await db.scalar(select(func.count()).select_from(ClienteFidelidade)) == 0
    s = await db.get(Sessao, sid)
    await db.refresh(s)
    assert s.cliente_fidelidade_id is None


async def test_desligada_e_isolamento(client: AsyncClient, db: AsyncSession) -> None:
    _, h, hc, mesa, burger = await _cenario(client, db, ativo=False)
    info = (await client.get(f"/api/publico/{mesa.qr_token}")).json()
    assert info["loja"]["fidelidade"] is None
    await _pedido(client, mesa, burger)
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/fidelidade",
        json={"telefone": "62999991234", "aceite": True},
    )
    assert r.json()["erro"] == "fidelidade_desligada"
    _, h2 = await dono_logado(client, db)
    assert (await client.get("/api/admin/fidelidade/clientes", headers=h2)).json() == []
    assert (await client.get("/api/admin/fidelidade", headers=h2)).json()["ativo"] is False
