"""Lugares da mesa, preço agendado, máximo por pedido, "serve N" e movimento por mesa."""

from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Evento, Produto
from app.services.operacao import aplicar_precos_agendados
from tests.fabrica import chave, criar_loja, criar_usuario, hoje_na_loja, logar
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir


async def test_lugares_da_mesa(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, _, _, mesa = await cenario(db, client)
    url = f"/api/admin/pontos/{mesa.id}"
    for ruim in (0, 100):
        assert (await client.patch(url, json={"lugares": ruim}, headers=h)).status_code == 422
    assert (await client.patch(url, json={"lugares": 4}, headers=h)).json()["lugares"] == 4
    # Mudar outra coisa não apaga.
    assert (await client.patch(url, json={"ativo": True}, headers=h)).json()["lugares"] == 4
    [m] = (await client.get("/api/atendente/mesas", headers=h)).json()
    assert m["lugares"] == 4
    assert (await client.patch(url, json={"lugares": None}, headers=h)).json()["lugares"] is None
    r = await client.post(
        "/api/admin/pontos/lote",
        json={"prefixo": "Varanda", "inicio": 1, "fim": 2, "lugares": 2},
        headers=h,
    )
    assert [p["lugares"] for p in r.json()] == [2, 2]


async def test_preco_agendado(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client)
    url = f"/api/admin/produtos/{burger.id}"
    hoje = hoje_na_loja()
    amanha = hoje + timedelta(days=1)

    async def mudar(**c):  # type: ignore[no-untyped-def]
        return await client.patch(url, json=c, headers=h)

    r = await mudar(preco_agendado="25.00")
    assert (r.status_code, r.json()["erro"]) == (422, "agenda_incompleta")
    r = await mudar(preco_agendado="25.00", preco_agendado_em=hoje.isoformat())
    assert (r.status_code, r.json()["erro"]) == (422, "agenda_invalida")
    r = await mudar(preco_agendado="25.00", preco_agendado_em=amanha.isoformat())
    assert r.status_code == 200 and r.json()["preco"] == "20.00"
    # Salvar outra coisa mantém a agenda; o cardápio público não a mostra.
    assert (await mudar(destaque=True)).json()["preco_agendado"] == "25.00"
    publico = f"/api/publico/{mesa.qr_token}/cardapio"
    assert "agendado" not in (await client.get(publico)).text

    fuso = ZoneInfo(loja.fuso)
    vira = datetime.combine(amanha, time.min, fuso).astimezone(UTC)
    assert await aplicar_precos_agendados(db, loja, vira - timedelta(seconds=1)) == 0
    assert await aplicar_precos_agendados(db, loja, vira) == 1
    assert await aplicar_precos_agendados(db, loja, vira) == 0
    d = (await client.get(url, headers=h)).json()
    assert (d["preco"], d["preco_agendado"], d["preco_agendado_em"]) == ("25.00", None, None)
    p = await pedir(client, mesa, (burger, "1"))
    assert p["pedido"]["total"] == "25.00"
    e = await db.scalar(select(Evento).where(Evento.tipo == "produto.preco"))
    assert (e.dados["de"], e.dados["para"], e.dados["agendado"]) == ("20.00", "25.00", True)
    assert "mudança agendada" in (await client.get("/api/admin/historico", headers=h)).text

    # Cancelar.
    await mudar(preco_agendado="30.00", preco_agendado_em=amanha.isoformat())
    r = await mudar(preco_agendado=None, preco_agendado_em=None)
    assert r.json()["preco_agendado"] is None
    assert await aplicar_precos_agendados(db, loja, vira) == 0

    # Já nasce agendado, e de uma loja não mexe na outra.
    outra = await criar_loja(db)
    r = await client.post(
        "/api/admin/produtos",
        json={
            "categoria_id": str(refri.categoria_id),
            "nome": "Novo",
            "preco": "5.00",
            "preco_agendado": "6.00",
            "preco_agendado_em": amanha.isoformat(),
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert await aplicar_precos_agendados(db, outra, vira) == 0


async def test_maximo_por_pedido_e_serve(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, burger, refri, mesa = await cenario(db, client, max_unidades_pedido=3)
    queijo = await db.scalar(select(Produto).where(Produto.id == refri.id))
    queijo.unidade = "kg"
    burger.serve_pessoas = 2
    await db.commit()
    url = f"/api/publico/{mesa.qr_token}/pedidos"

    def itens(*qs: str, produto=burger) -> dict:  # type: ignore[no-untyped-def]
        return {"itens": [{"produto_id": str(produto.id), "quantidade": q} for q in qs]}

    # Dividir em duas linhas não escapa do máximo.
    r = await client.post(url, json=itens("2", "2"), headers=chave())
    assert r.status_code == 409
    erros = r.json()["detalhes"]["itens"]
    assert [(e["indice"], e["erro"]) for e in erros] == [
        (0, "acima_do_maximo"),
        (1, "acima_do_maximo"),
    ]
    assert "até 3 por pedido" in erros[0]["mensagem"]
    assert (await client.post(url, json=itens("3"), headers=chave())).status_code == 201
    r = await client.post(url, json=itens("4.5", produto=refri), headers=chave())
    assert r.status_code == 201, r.text
    sid = r.json()["sessao"]["id"]
    r = await client.post(
        f"/api/atendente/sessoes/{sid}/pedidos", json=itens("10"), headers={**h, **chave()}
    )
    assert r.status_code == 201, r.text  # a equipe não tem limite

    c = (await client.get(f"/api/publico/{mesa.qr_token}/cardapio")).json()
    serve = {p["nome"]: p["serve_pessoas"] for k in c["categorias"] for p in k["produtos"]}
    assert serve == {"Burger": 2, "Refri": None}
    assert (await client.get("/api/admin/cardapio.pdf", headers=h)).status_code == 200


async def test_movimento_por_mesa(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0")
    mesa.ambiente, mesa.lugares = "Varanda", 4
    await db.commit()
    await abrir_turno(client, h)
    for q in ("1", "2"):
        sid = (await pedir(client, mesa, (burger, q)))["sessao"]["id"]
        await pagar_e_fechar(client, h, sid)
    rel = (await client.get("/api/admin/relatorios", headers=h)).json()
    assert rel["mesas"] == [
        {
            "mesa": "Mesa 01",
            "ambiente": "Varanda",
            "lugares": 4,
            "contas": 2,
            "total": "60.00",
            "ticket_medio": "30.00",
            "tempo_medio_min": 0,
        }
    ]
    csv = await client.get("/api/admin/relatorios/mesas.csv", headers=h)
    assert csv.status_code == 200 and "Varanda" in csv.text
    outra = await criar_loja(db)
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono", email="o@t.com.br"))
    assert (await client.get("/api/admin/relatorios", headers=ho)).json()["mesas"] == []
    assert Decimal(rel["resumo"]["vendas"]) == Decimal("60")
