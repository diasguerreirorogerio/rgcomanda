"""Cortesia, parte da quantidade para outra mesa, contagem de cédulas, checklist
e curva ABC."""

from datetime import UTC, datetime
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FichaTecnica, Insumo, MovimentoEstoque, PedidoItem, Sessao
from app.services import checklist, nfce
from tests.fabrica import criar_loja, criar_ponto, criar_produto, criar_usuario, logar
from tests.util_melhorias import abrir_turno, cenario, conta, pedir

D = Decimal


# --- Cortesia ------------------------------------------------------------------------------


async def test_cortesia_zera_o_item_e_desfaz(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client, taxa_servico_pct="10")
    p = await pedir(client, mesa, (burger, "2"), (refri, "1"))
    sid, (b, _) = p["sessao"]["id"], p["pedido"]["itens"]
    url = f"/api/atendente/itens/{b['id']}/cortesia"

    assert (await client.post(url, json={"motivo": " "}, headers=h)).status_code == 422
    r = await client.post(url, json={"motivo": "aniversário"}, headers=h)
    assert r.status_code == 200, r.text
    s = r.json()
    assert (D(s["subtotal"]), D(s["total"])) == (D("6.50"), D("7.15"))
    item = s["pedidos"][0]["itens"][0]
    assert item["cortesia"] is True and D(item["total"]) == 0
    assert D(s["pedidos"][0]["total"]) == D("6.50")
    assert (await client.post(url, json={"motivo": "de novo"}, headers=h)).status_code == 409

    # O cliente vê que é cortesia, mas não o motivo.
    publico = await client.get(f"/api/publico/{mesa.qr_token}/sessao")
    assert '"cortesia":true' in publico.text and "aniversário" not in publico.text
    # Fora da nota fiscal e no relatório pelo valor que seria cobrado.
    sessao = await db.scalar(select(Sessao).where(Sessao.id == sid))
    await db.refresh(sessao)
    dados = await nfce.montar_dados(db, loja, sessao)
    assert [i["descricao"] for i in dados["itens"]] == ["Refri"]
    rel = (await client.get("/api/admin/relatorios", headers=h)).json()
    assert [(c["item"], c["valor"], c["motivo"]) for c in rel["cortesias"]] == [
        ("Burger", "40.00", "aniversário")
    ]
    hist = (await client.get("/api/admin/historico", headers=h)).text
    assert "Item de cortesia" in hist and "R$ 40,00" in hist

    s = (await client.delete(url, headers=h)).json()
    assert D(s["subtotal"]) == D("46.50") and D(s["pedidos"][0]["total"]) == D("46.50")
    assert (await client.delete(url, headers=h)).json()["erro"] == "nao_e_cortesia"


async def test_cortesia_so_gerente_e_nunca_abaixo_do_pago(
    client: AsyncClient, db: AsyncSession
) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client)
    p = await pedir(client, mesa, (burger, "1"), (refri, "1"))
    url = f"/api/atendente/itens/{p['pedido']['itens'][0]['id']}/cortesia"
    caixa = await criar_usuario(db, loja, "caixa", email="cx@t.com.br")
    r = await client.post(url, json={"motivo": "amigo"}, headers=await logar(client, loja, caixa))
    assert r.status_code == 403
    await abrir_turno(client, h)
    sid = p["sessao"]["id"]
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos",
        json={"metodo": "credito", "valor": "10.00"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    r = await client.post(url, json={"motivo": "amigo"}, headers=h)
    assert (r.status_code, r.json()["erro"]) == (409, "pago_maior_que_total")
    assert D((await conta(client, h, sid))["total"]) == D("29.15")  # com a taxa de 10%

    # Item de outra loja não existe para esta.
    outra = await criar_loja(db, "outra")
    dono = await criar_usuario(db, outra, "dono", email="d@outra.com.br")
    h2 = await logar(client, outra, dono)
    assert (await client.post(url, json={"motivo": "amigo"}, headers=h2)).status_code == 404


# --- Parte da quantidade -------------------------------------------------------------------


async def test_mover_parte_da_quantidade_reparte_valor_e_estoque(
    client: AsyncClient, db: AsyncSession
) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client)
    outra = await criar_ponto(db, loja, "Mesa 02")
    pao = Insumo(loja_id=loja.id, nome="Pão", saldo=D("10"))
    db.add(pao)
    await db.flush()
    db.add(FichaTecnica(loja_id=loja.id, insumo_id=pao.id, produto_id=burger.id, quantidade=D("1")))
    await db.commit()
    p = await pedir(client, mesa, (burger, "3"))
    sid, i = p["sessao"]["id"], p["pedido"]["itens"][0]["id"]

    async def mover(q: str):  # type: ignore[no-untyped-def]
        return await client.post(
            f"/api/atendente/sessoes/{sid}/mover-itens",
            json={"ponto_id": str(outra.id), "itens": [i], "quantidades": {i: q}},
            headers=h,
        )

    for q in ("0", "4", "1.5"):
        assert (await mover(q)).json()["erro"] == "quantidade_invalida", q
    r = await mover("1")
    assert r.status_code == 200, r.text
    assert D(r.json()["subtotal"]) == D("40.00")
    assert D(r.json()["pedidos"][0]["itens"][0]["quantidade"]) == 2
    assert D(r.json()["pedidos"][0]["total"]) == D("40.00")
    nova = await db.scalar(select(Sessao).where(Sessao.ponto_id == outra.id))
    assert nova.subtotal == D("20.00")
    assert "1× Burger" in (await client.get("/api/admin/historico", headers=h)).text

    # Cancelar o que foi devolve só 1 pão ao estoque.
    foi = await db.scalar(select(PedidoItem.id).where(PedidoItem.id != i))
    r = await client.post(
        f"/api/atendente/itens/{foi}/cancelar", json={"motivo": "errado"}, headers=h
    )
    assert r.status_code == 200, r.text
    await db.refresh(pao)
    assert pao.saldo == D("8")
    assert await db.scalar(select(func.sum(MovimentoEstoque.quantidade))) == D("-2")


async def test_mover_item_por_peso_so_inteiro(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, cat, _, _, mesa = await cenario(db, client)
    outra = await criar_ponto(db, loja, "Mesa 02")
    frios = await criar_produto(db, loja, cat, "Frios", preco=D("50.00"), unidade="kg")
    p = await pedir(client, mesa, (frios, "0.500"))
    i = p["pedido"]["itens"][0]["id"]
    r = await client.post(
        f"/api/atendente/sessoes/{p['sessao']['id']}/mover-itens",
        json={"ponto_id": str(outra.id), "itens": [i], "quantidades": {i: "0.2"}},
        headers=h,
    )
    assert r.json()["erro"] == "item_por_peso"


# --- Contagem de cédulas -------------------------------------------------------------------


async def test_fechar_com_contagem_de_cedulas(client: AsyncClient, db: AsyncSession) -> None:
    _, h, *_ = await cenario(db, client)
    t = await abrir_turno(client, h)
    url = f"/api/caixa/turnos/{t['id']}/fechar"

    async def fechar(valor: str, cedulas: dict):  # type: ignore[no-untyped-def]
        return await client.post(url, json={"valor_contado": valor, "cedulas": cedulas}, headers=h)

    assert (await fechar("100.00", {"50.00": 1})).json()["erro"] == "contagem_nao_bate"
    assert (await fechar("90.00", {"30": 3})).json()["erro"] == "cedula_invalida"
    assert (await fechar("50.00", {"50": -1})).status_code == 422
    r = await fechar("100.50", {"0.25": 2, "50.00": 2, "10": 0})
    assert r.status_code == 200, r.text
    assert r.json()["diferenca"] == "0.50"
    assert r.json()["resumo"]["cedulas"] == [
        {"valor": "50.00", "quantidade": 2},
        {"valor": "0.25", "quantidade": 2},
    ]


# --- Checklist -----------------------------------------------------------------------------


async def test_checklist_marca_desmarca_e_mantem_ao_editar(
    client: AsyncClient, db: AsyncSession
) -> None:
    loja, h, *_ = await cenario(db, client)
    coz = await criar_usuario(db, loja, "cozinha", email="cz@t.com.br")
    hc = await logar(client, loja, coz)
    listas = {"abertura": [" Ligar o forno ", "Conferir o gelo"], "fechamento": ["Fechar o gás"]}
    assert (await client.put("/api/admin/checklist", json=listas, headers=hc)).status_code == 403
    r = await client.put("/api/admin/checklist", json=listas, headers=h)
    assert r.status_code == 200, r.text
    forno = r.json()["abertura"][0]
    assert forno["texto"] == "Ligar o forno" and forno["feito"] is False

    url = f"/api/painel/checklist/{forno['id']}"
    r = await client.put(url, json={"feito": True}, headers=hc)
    assert r.json()["abertura"][0]["por"] == coz.nome
    # Outra pessoa marcar de novo não troca quem fez.
    r = await client.put(url, json={"feito": True}, headers=h)
    assert r.json()["abertura"][0]["por"] == coz.nome
    # Editar a lista mantém a marca de quem ficou.
    listas["abertura"] = ["Conferir o gelo", "Ligar o forno"]
    r = await client.put("/api/admin/checklist", json=listas, headers=h)
    assert [i["feito"] for i in r.json()["abertura"]] == [False, True]
    r = await client.put(url, json={"feito": False}, headers=hc)
    assert not any(i["feito"] for i in r.json()["abertura"])

    outra = await criar_loja(db, "outra")
    h2 = await logar(client, outra, await criar_usuario(db, outra, "dono", email="d@o.com.br"))
    assert (await client.put(url, json={"feito": True}, headers=h2)).status_code == 404
    assert (await client.get("/api/painel/checklist", headers=h2)).json()["abertura"] == []


async def test_checklist_dia_vira_as_5h(db: AsyncSession) -> None:
    loja = await criar_loja(db)  # São Paulo, UTC-3
    assert checklist.dia_de_trabalho(loja, datetime(2026, 3, 2, 7, 59, tzinfo=UTC)).day == 1
    assert checklist.dia_de_trabalho(loja, datetime(2026, 3, 2, 8, 0, tzinfo=UTC)).day == 2


# --- Curva ABC -----------------------------------------------------------------------------


async def test_curva_abc(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    await criar_produto(db, loja, cat, "Encalhado", preco=D("9.00"))
    agua = await criar_produto(db, loja, cat, "Água", preco=D("1.00"))
    # Burger 80 (84%), Refri 13 (14%), Água 2 (2%).
    await pedir(client, mesa, (burger, "4"), (refri, "2"), (agua, "2"))
    linhas = (await client.get("/api/admin/relatorios", headers=h)).json()["abc"]
    assert [(x["classe"], x["produto"], x["quantidade"]) for x in linhas] == [
        ("A", "Burger", "4"),
        ("B", "Refri", "2"),
        ("C", "Água", "2"),
        ("C", "Encalhado", "0"),
    ]
    assert linhas[0]["participacao_pct"] == "84.2"
    csv = await client.get("/api/admin/relatorios/abc.csv", headers=h)
    assert "A;Burger;" in csv.text
