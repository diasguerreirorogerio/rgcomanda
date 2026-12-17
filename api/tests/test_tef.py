"""TEF: cobrança na maquininha pelo caixa (modo de teste e agente local)."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.util_melhorias import abrir_turno, cenario, conta, pedir


async def test_maquininha_de_teste_aprova_e_lanca_o_pagamento(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, *_, burger, refri, mesa = await cenario(db, client, tef={"modo": "fake"})
    sid = (await pedir(client, mesa, (burger, "1")))["sessao"]["id"]
    await abrir_turno(client, h)
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/tef",
        json={"metodo": "debito", "valor": "10.00", "parcelas": 2},
        headers=h,
    )
    assert r.json()["erro"] == "parcelas_invalidas"
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/tef", json={"metodo": "debito", "valor": "999.00"}, headers=h
    )
    assert r.json()["erro"] == "valor_maior_que_pendente"
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/tef",
        json={"metodo": "credito", "valor": "10.00", "parcelas": 2},
        headers=h,
    )
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["status"] == "aprovada" and corpo["nsu"]
    pag = corpo["conta"]["pagamentos"][0]
    assert pag["metodo"] == "credito" and pag["valor"] == "10.00"
    assert "2x" in pag["descricao"] and corpo["nsu"] in pag["descricao"]
    assert corpo["conta"]["total_pago"] == "10.00"
    # A conta avisa a tela do caixa que a maquininha está ligada.
    assert corpo["conta"]["tef_modo"] == "fake"
    assert corpo["conta"]["tef_parcelas_max"] == 12


async def test_desligado(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, *_, burger, refri, mesa = await cenario(db, client)
    sid = (await pedir(client, mesa, (refri, "1")))["sessao"]["id"]
    await abrir_turno(client, h)
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/tef", json={"metodo": "debito", "valor": "1.00"}, headers=h
    )
    assert r.status_code == 409 and r.json()["erro"] == "tef_desligado"


async def test_agente_local(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, *_, burger, refri, mesa = await cenario(db, client)
    r = await client.put("/api/admin/tef", json={"modo": "agente"}, headers=h)
    assert r.status_code == 200 and r.json()["token_definido"] is False
    r = await client.post("/api/admin/tef/token", headers=h)
    token = r.json()["token"]
    assert token.startswith("rgt_")
    assert "token" not in (await client.get("/api/admin/tef", headers=h)).json()
    ag = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/api/tef/agente/proxima", headers=ag)).json() == {"transacao": None}
    r = await client.get("/api/tef/agente/proxima", headers={"Authorization": "Bearer rgt_x"})
    assert r.status_code == 401

    sid = (await pedir(client, mesa, (burger, "1"), (refri, "2")))["sessao"]["id"]
    await abrir_turno(client, h)
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/tef", json={"metodo": "debito", "valor": "20.00"}, headers=h
    )
    tx = r.json()
    assert tx["status"] == "pendente"
    # Outra cobrança na mesma conta espera a primeira.
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/tef", json={"metodo": "debito", "valor": "1.00"}, headers=h
    )
    assert r.json()["erro"] == "tef_em_andamento"
    # Cancelar enquanto o agente não pegou.
    r = await client.post(f"/api/caixa/tef/{tx['id']}/cancelar", headers=h)
    assert r.json()["status"] == "cancelada"

    r = await client.post(
        f"/api/caixa/sessoes/{sid}/tef", json={"metodo": "debito", "valor": "20.00"}, headers=h
    )
    tx = r.json()
    r = await client.get("/api/tef/agente/proxima", headers=ag)
    assert r.json()["transacao"]["id"] == tx["id"]
    assert r.json()["transacao"]["valor"] == "20.00"
    r = await client.post(f"/api/caixa/tef/{tx['id']}/cancelar", headers=h)
    assert r.json()["erro"] == "tef_processando"
    # Negada: a conta não muda.
    r = await client.post(
        f"/api/tef/agente/{tx['id']}/resultado",
        json={"aprovada": False, "mensagem": "SALDO INSUFICIENTE"},
        headers=ag,
    )
    assert r.json()["status"] == "negada"
    assert (await conta(client, h, sid))["total_pago"] == "0.00"

    r = await client.post(
        f"/api/caixa/sessoes/{sid}/tef", json={"metodo": "credito", "valor": "20.00"}, headers=h
    )
    tx = r.json()
    await client.get("/api/tef/agente/proxima", headers=ag)
    r = await client.post(
        f"/api/tef/agente/{tx['id']}/resultado",
        json={"aprovada": True, "nsu": "123456", "autorizacao": "A1B2", "bandeira": "MASTERCARD"},
        headers=ag,
    )
    assert r.json()["status"] == "aprovada"
    r = await client.get(f"/api/caixa/tef/{tx['id']}", headers=h)
    assert r.json()["conta"]["total_pago"] == "20.00"
    assert "MASTERCARD NSU 123456" in r.json()["conta"]["pagamentos"][0]["descricao"]
    # Resultado repetido não lança de novo.
    r = await client.post(
        f"/api/tef/agente/{tx['id']}/resultado", json={"aprovada": True}, headers=ag
    )
    assert r.status_code == 409
    # Gerar outro token derruba o anterior.
    await client.post("/api/admin/tef/token", headers=h)
    assert (await client.get("/api/tef/agente/proxima", headers=ag)).status_code == 401
