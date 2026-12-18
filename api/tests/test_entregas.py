"""Entregadores: passar o pedido ao motoboy, taxa por entrega e acerto do dia."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fabrica import chave, criar_categoria, criar_produto, criar_usuario, dono_logado, logar

ONLINE = {
    "ativo": True,
    "retirada": True,
    "entrega": True,
    "bairros": [{"nome": "Centro", "taxa": "6.00"}],
    "pedido_minimo": "0.00",
    "tempo_retirada_min": 20,
    "tempo_entrega_min": 45,
    "pagamento": "na_entrega",
}
ENTREGA = {
    "modalidade": "entrega",
    "nome": "Bruno Lima",
    "telefone": "62988887777",
    "endereco": "Rua 10, 123",
    "bairro": "Centro",
}


async def _cenario(client: AsyncClient, db: AsyncSession):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    r = await client.put("/api/admin/online", json=ONLINE, headers=h)
    assert r.status_code == 200, r.text
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]
    return loja, h, burger, token


async def _pedido(client: AsyncClient, token: str, produto, entrega=ENTREGA) -> str:  # type: ignore[no-untyped-def]
    corpo = {"itens": [{"produto_id": str(produto.id), "quantidade": 1}], "entrega": entrega}
    r = await client.post(f"/api/publico/{token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    return r.json()["sessao"]["id"]


async def _entregador(client: AsyncClient, h: dict, nome: str, **extra) -> str:  # type: ignore[no-untyped-def]
    r = await client.post("/api/admin/entregadores", json={"nome": nome, **extra}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_cadastro_de_entregador(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _ = await _cenario(client, db)
    eid = await _entregador(client, h, "Zé  Moto", telefone="(62) 98888-1111", taxa_padrao="5.00")
    r = await client.post("/api/admin/entregadores", json={"nome": "zé moto"}, headers=h)
    assert r.json()["erro"] == "nome_em_uso"
    r = await client.put(
        f"/api/admin/entregadores/{eid}",
        json={"nome": "Zé Moto", "telefone": "62988881111", "taxa_padrao": None, "ativo": False},
        headers=h,
    )
    assert r.json()["ativo"] is False and r.json()["taxa_padrao"] is None
    lista = (await client.get("/api/admin/entregadores", headers=h)).json()
    assert lista[0]["nome"] == "Zé Moto" and lista[0]["telefone"] == "62988881111"

    # Caixa vê a lista, mas não cadastra.
    caixa = await criar_usuario(db, loja, "caixa")
    hc = await logar(client, loja, caixa)
    assert (await client.get("/api/admin/entregadores", headers=hc)).status_code == 200
    r = await client.post("/api/admin/entregadores", json={"nome": "Outro"}, headers=hc)
    assert r.status_code == 403


async def test_atribuir_entregar_e_acertar(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, token = await _cenario(client, db)
    caixa = await criar_usuario(db, loja, "caixa")
    hc = await logar(client, loja, caixa)
    ze = await _entregador(client, h, "Zé", taxa_padrao="5.00")
    ana = await _entregador(client, h, "Ana")  # sem taxa própria: ganha a taxa do cliente
    s1 = await _pedido(client, token, burger)
    s2 = await _pedido(client, token, burger)
    s3 = await _pedido(client, token, burger)
    retirada = await _pedido(client, token, burger, {**ENTREGA, "modalidade": "retirada"})

    dia = (await client.get("/api/caixa/entregas", headers=hc)).json()
    assert {s["id"] for s in dia["sem_entregador"]} == {s1, s2, s3}
    assert dia["sem_entregador"][0]["bairro"] == "Centro"

    r = await client.post(
        "/api/caixa/entregas", json={"sessao_id": retirada, "entregador_id": ze}, headers=hc
    )
    assert r.json()["erro"] == "nao_e_entrega"

    r = await client.post(
        "/api/caixa/entregas", json={"sessao_id": s1, "entregador_id": ze}, headers=hc
    )
    assert r.status_code == 201 and r.json()["taxa"] == "5.00"
    e1 = r.json()["id"]
    # Troca de entregador antes de sair: mesma entrega, taxa do novo.
    r = await client.post(
        "/api/caixa/entregas", json={"sessao_id": s1, "entregador_id": ana}, headers=hc
    )
    assert r.json()["id"] == e1 and r.json()["taxa"] == "6.00"
    r = await client.post(
        "/api/caixa/entregas", json={"sessao_id": s1, "entregador_id": ze}, headers=hc
    )
    assert r.json()["entregador"]["nome"] == "Zé"

    r = await client.post(f"/api/caixa/entregas/{e1}/status", json={"status": "saiu"}, headers=hc)
    assert r.json()["status"] == "saiu" and r.json()["saiu_em"]
    r = await client.post(
        "/api/caixa/entregas", json={"sessao_id": s1, "entregador_id": ana}, headers=hc
    )
    assert r.json()["erro"] == "entrega_em_andamento"
    r = await client.post(
        f"/api/caixa/entregas/{e1}/status", json={"status": "entregue"}, headers=hc
    )
    assert r.json()["status"] == "entregue"
    r = await client.post(f"/api/caixa/entregas/{e1}/status", json={"status": "saiu"}, headers=hc)
    assert r.json()["erro"] == "transicao_invalida"

    # Segunda entrega do Zé com taxa combinada na hora; a terceira é cancelada.
    r = await client.post(
        "/api/caixa/entregas",
        json={"sessao_id": s2, "entregador_id": ze, "taxa": "7.50"},
        headers=hc,
    )
    e2 = r.json()["id"]
    await client.post(f"/api/caixa/entregas/{e2}/status", json={"status": "entregue"}, headers=hc)
    r = await client.post(
        "/api/caixa/entregas", json={"sessao_id": s3, "entregador_id": ana}, headers=hc
    )
    e3 = r.json()["id"]
    await client.post(f"/api/caixa/entregas/{e3}/status", json={"status": "cancelada"}, headers=hc)

    dia = (await client.get("/api/caixa/entregas", headers=hc)).json()
    assert [s["id"] for s in dia["sem_entregador"]] == [s3]  # cancelada volta para a fila
    assert len(dia["entregas"]) == 3

    acerto = (await client.get("/api/caixa/entregas/acerto", headers=hc)).json()
    assert acerto["entregadores"] == [
        {
            "entregador_id": ze,
            "entregador": "Zé",
            "entregas": 2,
            "total": "12.50",
            "a_acertar": "12.50",
            "acertado": "0.00",
        }
    ]
    r = await client.post(
        "/api/caixa/entregas/acerto",
        json={"entregador_id": ze, "dia": acerto["dia"]},
        headers=hc,
    )
    assert r.json()["total"] == "12.50" and r.json()["entregas"] == 2
    r = await client.post(
        "/api/caixa/entregas/acerto",
        json={"entregador_id": ze, "dia": acerto["dia"]},
        headers=hc,
    )
    assert r.json()["erro"] == "nada_a_acertar"
    acerto = (await client.get("/api/caixa/entregas/acerto", headers=hc)).json()
    assert acerto["entregadores"][0]["a_acertar"] == "0.00"

    # Relatório do período, com CSV.
    rel = (await client.get("/api/admin/relatorios", headers=h)).json()["entregadores"]
    assert rel[0]["entregas"] == 2 and rel[0]["taxas"] == "12.50"
    r = await client.get("/api/admin/relatorios/entregadores.csv", headers=h)
    assert r.status_code == 200 and "Zé" in r.text


async def test_entregador_inativo_e_isolamento(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, token = await _cenario(client, db)
    ze = await _entregador(client, h, "Zé", ativo=False)
    s1 = await _pedido(client, token, burger)
    r = await client.post(
        "/api/caixa/entregas", json={"sessao_id": s1, "entregador_id": ze}, headers=h
    )
    assert r.json()["erro"] == "entregador_inativo"

    outra, h2, _, _ = await _cenario(client, db)
    r = await client.post(
        "/api/caixa/entregas", json={"sessao_id": s1, "entregador_id": ze}, headers=h2
    )
    assert r.status_code == 404
    assert (await client.get("/api/admin/entregadores", headers=h2)).json() == []
