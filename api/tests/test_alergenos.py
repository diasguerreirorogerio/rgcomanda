"""Alérgenos e restrições no cardápio."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fabrica import criar_categoria, criar_ponto, dono_logado


async def test_produto_com_alergenos_no_cardapio(db: AsyncSession, client: AsyncClient) -> None:
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    mesa = await criar_ponto(db, loja)
    r = await client.post(
        "/api/admin/produtos",
        json={
            "categoria_id": str(cat.id),
            "nome": "Pão de queijo",
            "preco": "6.00",
            "alergenos": ["lactose", "vegetariano", "lactose", "ovo"],
            "validade_horas": 48,
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    produto = r.json()
    # Sem repetição e na ordem da lista oficial.
    assert produto["alergenos"] == ["lactose", "ovo", "vegetariano"]
    assert produto["validade_horas"] == 48

    r = await client.post(
        "/api/admin/produtos",
        json={"categoria_id": str(cat.id), "nome": "X", "preco": "1.00", "alergenos": ["xyz"]},
        headers=h,
    )
    assert r.status_code == 422

    cardapio = (await client.get(f"/api/publico/{mesa.qr_token}/cardapio")).json()
    item = cardapio["categorias"][0]["produtos"][0]
    assert item["alergenos"] == ["lactose", "ovo", "vegetariano"]

    # Alterar limpa o cache do cardápio; `validade_horas: null` tira a sugestão.
    r = await client.patch(
        f"/api/admin/produtos/{produto['id']}",
        json={"alergenos": ["gluten"], "validade_horas": None},
        headers=h,
    )
    assert r.json()["alergenos"] == ["gluten"] and r.json()["validade_horas"] is None
    cardapio = (await client.get(f"/api/publico/{mesa.qr_token}/cardapio")).json()
    assert cardapio["categorias"][0]["produtos"][0]["alergenos"] == ["gluten"]
    # Sem enviar, mantém.
    r = await client.patch(f"/api/admin/produtos/{produto['id']}", json={"nome": "Pão"}, headers=h)
    assert r.json()["alergenos"] == ["gluten"]
