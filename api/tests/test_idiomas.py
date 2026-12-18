"""Cardápio em inglês e espanhol: o cliente troca o idioma no celular e o que
não tem tradução aparece em português."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GrupoAdicional, OpcaoAdicional, ProdutoGrupoAdicional
from tests.fabrica import criar_categoria, criar_ponto, criar_produto, dono_logado


async def _cenario(client: AsyncClient, db: AsyncSession):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    lanches = await criar_categoria(db, loja, "Lanches")
    burger = await criar_produto(
        db, loja, lanches, "X-Salada", preco=Decimal("25.00"), descricao="Pão, carne e salada"
    )
    suco = await criar_produto(db, loja, lanches, "Suco", preco=Decimal("8.00"))
    g = GrupoAdicional(loja_id=loja.id, nome="Extras", min_escolhas=0, max_escolhas=2)
    db.add(g)
    await db.flush()
    o = OpcaoAdicional(loja_id=loja.id, grupo_id=g.id, nome="Queijo", preco_extra=Decimal("3"))
    db.add_all([o, ProdutoGrupoAdicional(loja_id=loja.id, produto_id=burger.id, grupo_id=g.id)])
    await db.commit()
    return loja, h, lanches, burger, suco, g, o


async def test_traduzir_e_escolher_idioma(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, lanches, burger, suco, g, o = await _cenario(client, db)
    mesa = await criar_ponto(db, loja)

    lista = (await client.get("/api/admin/traducoes", headers=h)).json()
    assert {p["nome"] for p in lista["produtos"]} == {"X-Salada", "Suco"}
    assert lista["opcoes"][0]["grupo"] == "Extras"

    corpo = {
        "itens": [
            {"tipo": "categoria", "id": str(lanches.id), "en": {"nome": "Burgers"}},
            {
                "tipo": "produto",
                "id": str(burger.id),
                "en": {"nome": "Salad burger", "descricao": "Bun, beef and salad"},
                "es": {"nome": "Hamburguesa con ensalada"},
            },
            {"tipo": "grupo", "id": str(g.id), "en": {"nome": "Extras"}, "es": {"nome": "Extras"}},
            {"tipo": "opcao", "id": str(o.id), "en": {"nome": "Cheese"}, "es": {"nome": "Queso"}},
        ]
    }
    r = await client.put("/api/admin/traducoes", json=corpo, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["salvos"] == 4

    r = await client.put(
        "/api/admin/idiomas",
        json={"ativos": ["es", "en", "en"], "boas_vindas": {"en": "Welcome!", "es": " "}},
        headers=h,
    )
    assert r.json() == {"ativos": ["en", "es"], "boas_vindas": {"en": "Welcome!"}}

    info = (await client.get(f"/api/publico/{mesa.qr_token}")).json()["loja"]
    assert info["idiomas"] == ["pt", "en", "es"]
    assert info["boas_vindas_idiomas"] == {"en": "Welcome!"}

    pt = (await client.get(f"/api/publico/{mesa.qr_token}/cardapio")).json()
    cat = pt["categorias"][0]
    assert cat["nome"] == "Lanches" and "_tr" not in cat
    assert "_tr" not in cat["produtos"][0]

    en = (await client.get(f"/api/publico/{mesa.qr_token}/cardapio?idioma=en")).json()
    cat = en["categorias"][0]
    assert cat["nome"] == "Burgers"
    produtos = {p["id"]: p for p in cat["produtos"]}
    x = produtos[str(burger.id)]
    assert x["nome"] == "Salad burger" and x["descricao"] == "Bun, beef and salad"
    assert x["grupos"][0]["opcoes"][0]["nome"] == "Cheese"
    assert produtos[str(suco.id)]["nome"] == "Suco"  # sem tradução: fica em português
    assert en["loja"]["mensagem_boas_vindas"] == "Welcome!"

    es = (await client.get(f"/api/publico/lojas/{loja.slug}/cardapio?idioma=es")).json()
    x = next(p for p in es["categorias"][0]["produtos"] if p["id"] == str(burger.id))
    assert x["nome"] == "Hamburguesa con ensalada"
    assert x["descricao"] == "Pão, carne e salada"  # descrição sem tradução em espanhol
    assert es["categorias"][0]["nome"] == "Lanches"

    r = await client.get(f"/api/publico/lojas/{loja.slug}/cardapio?idioma=fr")
    assert r.status_code == 422

    # Apagar a tradução em inglês do produto.
    corpo = {"itens": [{"tipo": "produto", "id": str(burger.id), "en": {"nome": " "}}]}
    await client.put("/api/admin/traducoes", json=corpo, headers=h)
    en = (await client.get(f"/api/publico/lojas/{loja.slug}/cardapio?idioma=en")).json()
    x = next(p for p in en["categorias"][0]["produtos"] if p["id"] == str(burger.id))
    assert x["nome"] == "X-Salada"


async def test_traducao_de_outra_loja(client: AsyncClient, db: AsyncSession) -> None:
    _, _, _, burger, *_ = await _cenario(client, db)
    _, h2 = await dono_logado(client, db)
    corpo = {"itens": [{"tipo": "produto", "id": str(burger.id), "en": {"nome": "Hack"}}]}
    r = await client.put("/api/admin/traducoes", json=corpo, headers=h2)
    assert r.status_code == 404
