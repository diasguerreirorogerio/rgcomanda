"""Quem pediu, pedido urgente, produto só da equipe e tempo de preparo por produto."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Pedido, Produto, Sessao, Sugestao
from app.services.sessao import expirar_sessoes_inativas
from tests.fabrica import chave, criar_loja, criar_usuario, hoje_na_loja, logar
from tests.util_melhorias import cenario, pedir


async def test_quem_pediu(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client)
    await pedir(client, mesa, (burger, "1"), nome_cliente="Ana")
    r = await pedir(client, mesa, (burger, "2"), (refri, "1"), nome_cliente="Beto")
    await pedir(client, mesa, (refri, "1"))
    sid = r["sessao"]["id"]
    s = (await client.get(f"/api/publico/{mesa.qr_token}/sessao")).json()
    assert s["nome_cliente"] == "Ana"  # o da conta continua sendo o primeiro
    assert [p["nome_cliente"] for p in s["pedidos"]] == ["Ana", "Beto", None]
    painel = (await client.get("/api/painel/pedidos", headers=h)).json()["pedidos"]
    assert [p["nome_cliente"] for p in painel] == ["Ana", "Beto"]
    c = (await client.get(f"/api/caixa/sessoes/{sid}", headers=h)).json()
    assert c["pedidos"][1]["nome_cliente"] == "Beto"

    # LGPD: some 30 dias depois de fechar; conta recente fica.
    agora = datetime.now(UTC)
    for dias, resta in ((29, 2), (31, 0)):
        await db.execute(
            update(Sessao).values(status="fechada", fechada_em=agora - timedelta(days=dias))
        )
        await db.commit()
        await expirar_sessoes_inativas(db, loja, agora)
        await db.commit()
        nomes = list(await db.scalars(select(Pedido.nome_cliente)))
        assert len([n for n in nomes if n]) == resta


async def test_pedido_urgente(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client)
    pid = (await pedir(client, mesa, (burger, "1")))["pedido"]["id"]
    url = f"/api/atendente/pedidos/{pid}/urgente"
    r = await client.put(url, json={"urgente": True}, headers=h)
    assert r.status_code == 200 and r.json()["pedidos"][0]["urgente"] is True
    [p] = (await client.get("/api/painel/pedidos", headers=h)).json()["pedidos"]
    assert p["urgente"] is True
    assert (
        "marcado como urgente"
        in (await client.get("/api/admin/historico?grupo=pedidos", headers=h)).text
    )
    r = await client.put(url, json={"urgente": False}, headers=h)
    assert r.json()["pedidos"][0]["urgente"] is False

    hc = await logar(
        client, loja, await criar_usuario(db, loja, "cozinha", email="cozinha@t.com.br")
    )
    assert (await client.put(url, json={"urgente": True}, headers=hc)).status_code == 403
    outra = await criar_loja(db)
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono", email="o@t.com.br"))
    assert (await client.put(url, json={"urgente": True}, headers=ho)).status_code == 404

    for st in ("em_preparo", "pronto"):
        await client.patch(f"/api/painel/pedidos/{pid}", json={"status": st}, headers=h)
    r = await client.put(url, json={"urgente": True}, headers=h)
    assert (r.status_code, r.json()["erro"]) == (409, "status_invalido")


async def test_produto_so_da_equipe(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client)
    db.add(Sugestao(loja_id=loja.id, produto_id=burger.id, produto_sugerido_id=refri.id))
    await db.commit()
    r = await client.patch(f"/api/admin/produtos/{refri.id}", json={"so_equipe": True}, headers=h)
    assert r.json()["so_equipe"] is True

    def produtos(c: dict) -> dict:
        return {p["nome"]: p for k in c["categorias"] for p in k["produtos"]}

    for url in (
        f"/api/publico/{mesa.qr_token}/cardapio",
        f"/api/publico/lojas/{loja.slug}/cardapio",
    ):
        r = await client.get(url)
        assert list(produtos(r.json())) == ["Burger"]
        assert str(refri.id) not in r.text  # nem como sugestão
    r = await client.get("/api/atendente/cardapio", headers=h)
    assert set(produtos(r.json())) == {"Burger", "Refri"}

    corpo = {"itens": [{"produto_id": str(refri.id), "quantidade": "1"}]}
    r = await client.post(f"/api/publico/{mesa.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 409
    assert r.json()["detalhes"]["itens"][0]["erro"] == "produto_indisponivel"
    r = await client.post(
        f"/api/atendente/pontos/{mesa.id}/pedidos", json=corpo, headers={**h, **chave()}
    )
    assert r.status_code == 201, r.text
    # Só com itens da equipe não há o que imprimir para o cliente.
    await client.patch(f"/api/admin/produtos/{burger.id}", json={"so_equipe": True}, headers=h)
    assert (await client.get("/api/admin/cardapio.pdf", headers=h)).status_code == 404


async def test_tempo_de_preparo_por_produto(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    suco = Produto(loja_id=loja.id, categoria_id=cat.id, nome="Suco", preco=5, setor_preparo="bar")
    db.add(suco)
    await db.commit()
    agora = datetime.now(UTC)
    for itens, minutos in (
        (((burger, "1"), (burger, "1"), (refri, "1")), 20),
        (((burger, "1"), (suco, "1")), 10),
    ):
        pid = (await pedir(client, mesa, *itens))["pedido"]["id"]
        await db.execute(
            update(Pedido)
            .where(Pedido.id == pid)
            .values(
                confirmado_em=agora, preparo_em=agora, pronto_em=agora + timedelta(minutes=minutos)
            )
        )
    await pedir(client, mesa, (burger, "1"))  # ainda na cozinha: não conta
    await db.commit()
    ontem = (hoje_na_loja() - timedelta(days=1)).isoformat()
    rel = (await client.get(f"/api/admin/relatorios?de={ontem}", headers=h)).json()
    assert rel["preparo"] == [
        {"produto": "Burger", "pedidos": 2, "tempo_medio_min": 15, "maior_tempo_min": 20},
        {"produto": "Suco", "pedidos": 1, "tempo_medio_min": 10, "maior_tempo_min": 10},
    ]
    r = await client.get(f"/api/admin/relatorios/preparo.csv?de={ontem}", headers=h)
    assert r.status_code == 200 and "Burger" in r.text
