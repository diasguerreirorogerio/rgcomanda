"""Painel de senhas na TV."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Pedido
from tests.fabrica import criar_ponto
from tests.util_melhorias import cenario, pedir


async def test_painel_de_senhas(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, *_, burger, refri, mesa = await cenario(db, client)
    balcao = await criar_ponto(db, loja, "Balcão", tipo="balcao")
    totem = await criar_ponto(db, loja, "Totem 1", tipo="totem")

    r = await client.get("/api/admin/senhas", headers=h)
    assert r.json()["ativo"] is False and r.json()["link"] is None
    r = await client.put(
        "/api/admin/senhas", json={"ativo": True, "mostrar_nome": True}, headers=h
    )
    assert r.status_code == 200, r.text
    link = r.json()["link"]
    token = link.rsplit("/", 1)[1]
    assert link.endswith(f"/senhas/{token}")

    p_mesa = await pedir(client, mesa, (burger, "1"))
    p1 = await pedir(client, balcao, (burger, "1"), nome_cliente="Maria Souza")
    p2 = await pedir(client, totem, (burger, "1"))

    r = await client.get(f"/api/publico/senhas/{token}")
    assert r.status_code == 200, r.text
    corpo = r.json()
    numeros = [i["numero"] for i in corpo["preparando"]]
    assert numeros == [p1["pedido"]["numero"], p2["pedido"]["numero"]]
    assert p_mesa["pedido"]["numero"] not in numeros  # mesa não aparece
    assert corpo["preparando"][0]["nome"] == "Maria"
    assert corpo["prontos"] == []

    r = await client.patch(
        f"/api/painel/pedidos/{p1['pedido']['id']}", json={"status": "pronto"}, headers=h
    )
    assert r.status_code == 200, r.text
    corpo = (await client.get(f"/api/publico/senhas/{token}")).json()
    assert [i["numero"] for i in corpo["prontos"]] == [p1["pedido"]["numero"]]
    assert [i["numero"] for i in corpo["preparando"]] == [p2["pedido"]["numero"]]

    # Pronto há muito tempo sai da tela.
    await db.execute(
        update(Pedido)
        .where(Pedido.id == p1["pedido"]["id"])
        .values(pronto_em=datetime.now(UTC) - timedelta(hours=1))
    )
    await db.commit()
    corpo = (await client.get(f"/api/publico/senhas/{token}")).json()
    assert corpo["prontos"] == []

    # Trocar o link derruba o anterior; desligar tira do ar.
    novo = (await client.post("/api/admin/senhas/link", headers=h)).json()["link"]
    assert novo != link
    assert (await client.get(f"/api/publico/senhas/{token}")).status_code == 404
    await client.put("/api/admin/senhas", json={"ativo": False}, headers=h)
    assert (await client.get(f"/api/publico/senhas/{novo.rsplit('/', 1)[1]}")).status_code == 404
