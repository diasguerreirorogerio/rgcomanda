"""Fiado: limite, turno, estorno, recebimento, ajuste, perfis e isolamento."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClienteFiado, MovimentoFiado, Pagamento
from tests.fabrica import criar_loja, criar_usuario, hoje_na_loja, logar
from tests.util_melhorias import abrir_turno, cenario, conta, pedir


async def _cliente(client: AsyncClient, h: dict, **campos) -> dict:  # type: ignore[no-untyped-def]
    corpo = {"nome": "João da Silva", "limite": "50.00", **campos}
    r = await client.post("/api/admin/fiado", json=corpo, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def _receber(client, h, cid, valor, saldo, metodo="dinheiro"):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/caixa/fiado/{cid}/receber",
        json={"valor": valor, "metodo": metodo, "saldo": saldo},
        headers=h,
    )


async def test_compra_limite_e_turno(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0.00")
    c = await _cliente(client, h, telefone="(62) 99999-1234")
    assert c["telefone"] == "62999991234" and c["disponivel"] == "50.00"
    sid = (await pedir(client, mesa, (burger, "3")))["sessao"]["id"]  # R$ 60
    url = f"/api/caixa/sessoes/{sid}/fiado"
    r = await client.post(url, json={"cliente_id": c["id"]}, headers=h)
    assert (r.status_code, r.json()["erro"]) == (409, "turno_fechado")
    await abrir_turno(client, h)
    r = await client.post(url, json={"cliente_id": c["id"]}, headers=h)
    assert (r.status_code, r.json()["erro"]) == (409, "limite_fiado")
    assert "R$ 50,00" in r.json()["mensagem"]
    for valor, erro in (("0.00", "valor_invalido"), ("60.01", "valor_maior_que_pendente")):
        r = await client.post(url, json={"cliente_id": c["id"], "valor": valor}, headers=h)
        assert (r.status_code, r.json()["erro"]) == (422, erro)

    r = await client.post(url, json={"cliente_id": c["id"], "valor": "50.00"}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["cliente"]["saldo"] == "50.00"
    assert r.json()["cliente"]["disponivel"] == "0.00"
    assert (await conta(client, h, sid))["pendente"] == "10.00"
    await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos",
        json={"metodo": "dinheiro", "valor": "10.00"},
        headers=h,
    )
    resumo = (await client.get("/api/caixa/turnos/atual", headers=h)).json()["resumo"]
    # O fiado aparece por método, mas não é dinheiro recebido nem está na gaveta.
    assert {m["metodo"]: m["total"] for m in resumo["por_metodo"]} == {
        "dinheiro": "10.00",
        "fiado": "50.00",
    }
    assert resumo["total_recebido"] == "10.00"
    assert resumo["dinheiro_esperado"] == "110.00"
    hoje = hoje_na_loja().isoformat()
    rel = (await client.get(f"/api/admin/relatorios?de={hoje}", headers=h)).json()
    assert {m["nome"] for m in rel["pagamentos"]} == {"Dinheiro", "Fiado (a receber)"}


async def test_recebimento(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0.00")
    c = await _cliente(client, h, limite=None)
    assert c["limite"] is None and c["disponivel"] is None
    r = await _receber(client, h, c["id"], "1.00", "0.00")
    assert (r.status_code, r.json()["erro"]) == (409, "turno_fechado")
    await abrir_turno(client, h)
    sid = (await pedir(client, mesa, (burger, "3")))["sessao"]["id"]
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/fiado", json={"cliente_id": c["id"]}, headers=h
    )
    assert r.status_code == 201

    assert (await _receber(client, h, c["id"], "60.01", "60.00")).status_code == 422
    assert (await _receber(client, h, c["id"], "0.00", "60.00")).status_code == 422
    r = await _receber(client, h, c["id"], "20.00", "60.00")
    assert r.status_code == 200 and r.json()["saldo"] == "40.00"
    # Toque repetido: chega com a dívida antiga e não recebe de novo.
    r = await _receber(client, h, c["id"], "20.00", "60.00")
    assert (r.status_code, r.json()["erro"]) == (409, "saldo_mudou")
    r = await _receber(client, h, c["id"], "40.00", "40.00", "pix_balcao")
    assert r.json()["saldo"] == "0.00"

    turno = (await client.get("/api/caixa/turnos/atual", headers=h)).json()
    resumo = turno["resumo"]
    assert [(m["metodo"], m["total"]) for m in resumo["fiado_recebido"]] == [
        ("dinheiro", "20.00"),
        ("pix_balcao", "40.00"),
    ]
    assert resumo["dinheiro_esperado"] == "120.00"  # fundo + fiado em dinheiro
    r = await client.post(
        f"/api/caixa/turnos/{turno['id']}/fechar", json={"valor_contado": "120.00"}, headers=h
    )
    assert r.json()["diferenca"] == "0.00"
    assert len(r.json()["resumo"]["fiado_recebido"]) == 2  # fica no fechamento gravado

    m = (await client.get(f"/api/admin/fiado/{c['id']}/movimentos", headers=h)).json()
    assert [(x["tipo"], x["valor"], x["saldo_apos"]) for x in m] == [
        ("recebimento", "-40.00", "0.00"),
        ("recebimento", "-20.00", "40.00"),
        ("compra", "60.00", "60.00"),
    ]


async def test_estorno_tira_da_divida(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, burger, _, mesa = await cenario(
        db, client, taxa_servico_pct="0.00", fechar_conta_paga_auto=False
    )
    c = await _cliente(client, h)
    await abrir_turno(client, h)
    sid = (await pedir(client, mesa, (burger, "2")))["sessao"]["id"]

    async def comprar() -> str:
        r = await client.post(
            f"/api/caixa/sessoes/{sid}/fiado", json={"cliente_id": c["id"]}, headers=h
        )
        assert r.status_code == 201, r.text
        return r.json()["pagamento_id"]

    async def estornar(pid: str):  # type: ignore[no-untyped-def]
        return await client.post(
            f"/api/caixa/pagamentos/{pid}/estornar", json={"motivo": "lançou errado"}, headers=h
        )

    assert (await estornar(await comprar())).status_code == 200
    assert (await conta(client, h, sid))["pendente"] == "40.00"
    lista = (await client.get("/api/admin/fiado", headers=h)).json()
    assert lista["a_receber"] == "0.00"

    pid = await comprar()
    await _receber(client, h, c["id"], "5.00", "40.00")
    r = await estornar(pid)
    assert (r.status_code, r.json()["erro"]) == (409, "fiado_ja_recebido")
    assert (await conta(client, h, sid))["pendente"] == "0.00"  # nada mudou
    lista = (await client.get("/api/admin/fiado", headers=h)).json()
    assert lista["a_receber"] == "35.00"


async def test_cadastro_ajuste_e_exclusao(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0.00")
    assert (await client.post("/api/admin/fiado", json={"nome": " "}, headers=h)).status_code == 422
    c = await _cliente(client, h)
    url = f"/api/admin/fiado/{c['id']}"
    r = await client.post(f"{url}/ajuste", json={"saldo": "30.00", "motivo": "caderno"}, headers=h)
    assert r.json()["saldo"] == "30.00" and r.json()["disponivel"] == "20.00"
    r = await client.post(f"{url}/ajuste", json={"saldo": "30.00", "motivo": "caderno"}, headers=h)
    assert r.status_code == 422
    r = await client.put(url, json={"nome": "João", "limite": "80.00", "ativo": False}, headers=h)
    assert r.json()["limite"] == "80.00"
    hist = (await client.get("/api/admin/historico?grupo=contas", headers=h)).text
    assert "Limite do fiado alterado" in hist and "Dívida do fiado ajustada" in hist
    assert "João" not in hist

    await abrir_turno(client, h)
    sid = (await pedir(client, mesa, (burger, "1")))["sessao"]["id"]
    venda = f"/api/caixa/sessoes/{sid}/fiado"
    r = await client.post(venda, json={"cliente_id": c["id"]}, headers=h)
    assert (r.status_code, r.json()["erro"]) == (409, "fiado_bloqueado")
    # Bloqueado para comprar, mas continua na lista para pagar.
    assert len((await client.get("/api/caixa/fiado", headers=h)).json()) == 1
    await client.put(url, json={"nome": "João", "limite": None}, headers=h)
    assert (await client.post(venda, json={"cliente_id": c["id"]}, headers=h)).status_code == 201

    r = await client.delete(url, headers=h)
    assert (r.status_code, r.json()["erro"]) == (409, "cliente_devendo")
    await _receber(client, h, c["id"], "50.00", "50.00")
    assert (await client.delete(url, headers=h)).status_code == 204
    assert (await client.get("/api/admin/fiado", headers=h)).json()["clientes"] == []
    db.expire_all()
    salvo = await db.scalar(select(ClienteFiado))
    assert (salvo.nome, salvo.telefone) == ("Cliente excluído", None)
    assert "João" not in (await db.scalar(select(Pagamento.descricao)))
    assert len(list(await db.scalars(select(MovimentoFiado)))) == 3  # o caixa ainda bate


async def test_perfis_e_outra_loja(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client)
    c = await _cliente(client, h, telefone="62999991234", observacao="vizinho")
    hc = await logar(client, loja, await criar_usuario(db, loja, "caixa", email="cx@t.com.br"))
    r = await client.get("/api/caixa/fiado", headers=hc)
    assert r.status_code == 200 and "62999991234" not in r.text and "vizinho" not in r.text
    assert (await client.get("/api/admin/fiado", headers=hc)).status_code == 403
    ha = await logar(client, loja, await criar_usuario(db, loja, "atendente", email="a@t.com.br"))
    assert (await client.get("/api/caixa/fiado", headers=ha)).status_code == 403

    outra = await criar_loja(db)
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono", email="o@t.com.br"))
    await abrir_turno(client, ho)
    assert (await client.get("/api/admin/fiado", headers=ho)).json()["clientes"] == []
    assert (await client.get("/api/caixa/fiado", headers=ho)).json() == []
    url = f"/api/admin/fiado/{c['id']}"
    ajuste = {"saldo": "1.00", "motivo": "teste"}
    for r in (
        await client.get(f"{url}/movimentos", headers=ho),
        await client.put(url, json={"nome": "Xis"}, headers=ho),
        await client.post(f"{url}/ajuste", json=ajuste, headers=ho),
        await client.delete(url, headers=ho),
        await _receber(client, ho, c["id"], "1.00", "0.00"),
    ):
        assert r.status_code == 404
    db.expire_all()
    assert (await db.scalar(select(ClienteFiado.saldo))) == Decimal("0.00")
