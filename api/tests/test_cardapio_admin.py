import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Produto
from app.tenancy import ativar_loja
from tests.fabrica import (
    criar_categoria,
    criar_loja,
    criar_produto,
    criar_usuario,
    dono_logado,
    logar,
)

# --- Categorias -------------------------------------------------------------------


async def test_crud_de_categoria(client: AsyncClient, db: AsyncSession):
    _, h = await dono_logado(client, db)
    r = await client.post(
        "/api/admin/categorias",
        json={"nome": " Café da manhã ", "horario_disponivel": {"inicio": "06:00", "fim": "11:00"}},
        headers=h,
    )
    assert r.status_code == 201, r.text
    cat = r.json()
    assert cat["nome"] == "Café da manhã"
    assert cat["horario_disponivel"] == {"inicio": "06:00", "fim": "11:00", "dias": None}
    assert cat["ordem"] == 0

    r = await client.post("/api/admin/categorias", json={"nome": "Bebidas"}, headers=h)
    assert r.json()["ordem"] == 1

    r = await client.patch(
        f"/api/admin/categorias/{cat['id']}",
        json={"horario_disponivel": None, "ativo": False},
        headers=h,
    )
    assert r.json()["horario_disponivel"] is None and r.json()["ativo"] is False

    r = await client.delete(f"/api/admin/categorias/{cat['id']}", headers=h)
    assert r.status_code == 204
    r = await client.get("/api/admin/categorias", headers=h)
    assert [c["nome"] for c in r.json()] == ["Bebidas"]


@pytest.mark.parametrize(
    "horario",
    [
        {"inicio": "6:00", "fim": "11:00"},
        {"inicio": "25:00", "fim": "11:00"},
        {"inicio": "10:00", "fim": "10:00"},
        {"inicio": "10:00", "fim": "11:00", "dias": [7]},
    ],
)
async def test_horario_invalido(client: AsyncClient, db: AsyncSession, horario: dict):
    _, h = await dono_logado(client, db)
    r = await client.post(
        "/api/admin/categorias", json={"nome": "X", "horario_disponivel": horario}, headers=h
    )
    assert r.status_code == 422


async def test_nao_exclui_categoria_com_produtos(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    await criar_produto(db, loja, cat)
    r = await client.delete(f"/api/admin/categorias/{cat.id}", headers=h)
    assert r.status_code == 409
    assert r.json()["erro"] == "categoria_com_produtos"


async def test_ordenar_categorias(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    a = await criar_categoria(db, loja, "A", ordem=0)
    b = await criar_categoria(db, loja, "B", ordem=1)
    c = await criar_categoria(db, loja, "C", ordem=2)

    r = await client.put(
        "/api/admin/categorias/ordem", json={"ids": [str(c.id), str(a.id), str(b.id)]}, headers=h
    )
    assert r.status_code == 204
    r = await client.get("/api/admin/categorias", headers=h)
    assert [x["nome"] for x in r.json()] == ["C", "A", "B"]

    # Lista incompleta ou com repetição é recusada.
    r = await client.put(
        "/api/admin/categorias/ordem", json={"ids": [str(a.id), str(b.id)]}, headers=h
    )
    assert r.status_code == 400 and r.json()["erro"] == "ordem_incompleta"
    r = await client.put(
        "/api/admin/categorias/ordem", json={"ids": [str(a.id), str(a.id), str(b.id)]}, headers=h
    )
    assert r.status_code == 422


# --- Produtos ---------------------------------------------------------------------


async def test_crud_de_produto_com_dinheiro_em_decimal(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    r = await client.post(
        "/api/admin/produtos",
        json={
            "categoria_id": str(cat.id),
            "nome": "Misto quente",
            "preco": "14.90",
            "setor_preparo": "chapa",
            "codigo": " M01 ",
            "descricao": "   ",
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["preco"] == "14.90"  # string, nunca float
    assert p["codigo"] == "M01" and p["descricao"] is None
    assert p["unidade"] == "un" and p["disponivel"] is True

    r = await client.patch(
        f"/api/admin/produtos/{p['id']}",
        json={"preco": "0.10", "disponivel": False, "codigo": None},
        headers=h,
    )
    assert r.json()["preco"] == "0.10"
    assert r.json()["disponivel"] is False and r.json()["codigo"] is None

    r = await client.get(f"/api/admin/produtos?categoria_id={cat.id}", headers=h)
    assert [x["nome"] for x in r.json()] == ["Misto quente"]

    assert (await client.delete(f"/api/admin/produtos/{p['id']}", headers=h)).status_code == 204
    assert (await client.get(f"/api/admin/produtos/{p['id']}", headers=h)).status_code == 404


@pytest.mark.parametrize("preco", ["-1.00", "10.999", 10.5, "abc", "12345678901.00"])
async def test_preco_invalido(client: AsyncClient, db: AsyncSession, preco):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    r = await client.post(
        "/api/admin/produtos",
        json={"categoria_id": str(cat.id), "nome": "X", "preco": preco},
        headers=h,
    )
    assert r.status_code == 422, preco


@pytest.mark.parametrize(("entrada", "saida"), [("10.5", "10.50"), (7, "7.00"), ("0", "0.00")])
async def test_preco_normalizado_em_duas_casas(
    client: AsyncClient, db: AsyncSession, entrada, saida
):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    r = await client.post(
        "/api/admin/produtos",
        json={"categoria_id": str(cat.id), "nome": "X", "preco": entrada},
        headers=h,
    )
    assert r.status_code == 201 and r.json()["preco"] == saida


async def test_setor_e_unidade_validados(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    base = {"categoria_id": str(cat.id), "nome": "X", "preco": "1.00"}
    for extra in ({"setor_preparo": "forno"}, {"unidade": "litro"}):
        r = await client.post("/api/admin/produtos", json={**base, **extra}, headers=h)
        assert r.status_code == 422


async def test_codigo_interno_unico_na_loja(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    corpo = {"categoria_id": str(cat.id), "nome": "A", "preco": "1.00", "codigo": "X1"}
    assert (await client.post("/api/admin/produtos", json=corpo, headers=h)).status_code == 201
    r = await client.post("/api/admin/produtos", json={**corpo, "nome": "B"}, headers=h)
    assert r.status_code == 409 and r.json()["erro"] == "codigo_em_uso"
    # Sem código pode repetir à vontade.
    for nome in ("C", "D"):
        r = await client.post(
            "/api/admin/produtos", json={**corpo, "nome": nome, "codigo": None}, headers=h
        )
        assert r.status_code == 201


async def test_mover_produto_de_categoria_vai_para_o_fim(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    a = await criar_categoria(db, loja, "A")
    b = await criar_categoria(db, loja, "B")
    await criar_produto(db, loja, b, "B1", ordem=0)
    p = await criar_produto(db, loja, a, "A1", ordem=0)
    r = await client.patch(
        f"/api/admin/produtos/{p.id}", json={"categoria_id": str(b.id)}, headers=h
    )
    assert r.json()["categoria_id"] == str(b.id) and r.json()["ordem"] == 1


async def test_ordenar_produtos_da_categoria(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    p1 = await criar_produto(db, loja, cat, "P1", ordem=0)
    p2 = await criar_produto(db, loja, cat, "P2", ordem=1)
    r = await client.put(
        "/api/admin/produtos/ordem",
        json={"categoria_id": str(cat.id), "ids": [str(p2.id), str(p1.id)]},
        headers=h,
    )
    assert r.status_code == 204
    r = await client.get(f"/api/admin/produtos?categoria_id={cat.id}", headers=h)
    assert [x["nome"] for x in r.json()] == ["P2", "P1"]


# --- Adicionais ---------------------------------------------------------------------


async def test_grupo_com_opcoes_e_regra_de_obrigatorio(client: AsyncClient, db: AsyncSession):
    _, h = await dono_logado(client, db)
    r = await client.post(
        "/api/admin/adicionais",
        json={
            "nome": "Ponto da carne",
            "obrigatorio": True,
            "max_escolhas": 1,
            "opcoes": [{"nome": "Mal passada"}, {"nome": "Ao ponto"}, {"nome": "Bem passada"}],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    g = r.json()
    assert g["obrigatorio"] is True and g["min_escolhas"] == 1
    assert [o["nome"] for o in g["opcoes"]] == ["Mal passada", "Ao ponto", "Bem passada"]
    assert g["opcoes"][0]["preco_extra"] == "0.00"

    # Tornar opcional zera o mínimo.
    r = await client.patch(
        f"/api/admin/adicionais/{g['id']}", json={"obrigatorio": False}, headers=h
    )
    assert r.json()["min_escolhas"] == 0 and r.json()["obrigatorio"] is False

    # Mínimo >= 1 torna obrigatório.
    r = await client.patch(f"/api/admin/adicionais/{g['id']}", json={"min_escolhas": 1}, headers=h)
    assert r.json()["obrigatorio"] is True

    r = await client.patch(
        f"/api/admin/adicionais/{g['id']}", json={"min_escolhas": 3, "max_escolhas": 2}, headers=h
    )
    assert r.status_code == 422 and r.json()["erro"] == "escolhas_invalidas"


@pytest.mark.parametrize(
    "corpo",
    [
        {"nome": "X", "min_escolhas": 2, "max_escolhas": 1},
        {"nome": "X", "max_escolhas": 0},
        {"nome": "X", "min_escolhas": -1},
        {"nome": "X", "opcoes": [{"nome": "Y", "preco_extra": "-1"}]},
    ],
)
async def test_grupo_invalido(client: AsyncClient, db: AsyncSession, corpo: dict):
    _, h = await dono_logado(client, db)
    assert (await client.post("/api/admin/adicionais", json=corpo, headers=h)).status_code == 422


async def test_crud_e_ordem_de_opcoes(client: AsyncClient, db: AsyncSession):
    _, h = await dono_logado(client, db)
    g = (
        await client.post(
            "/api/admin/adicionais", json={"nome": "Extras", "max_escolhas": 3}, headers=h
        )
    ).json()
    ids = []
    for nome, preco in (("Bacon", "4.00"), ("Ovo", "2.50")):
        r = await client.post(
            f"/api/admin/adicionais/{g['id']}/opcoes",
            json={"nome": nome, "preco_extra": preco},
            headers=h,
        )
        assert r.status_code == 201
        ids.append(r.json()["id"])

    r = await client.patch(
        f"/api/admin/adicionais/opcoes/{ids[0]}",
        json={"disponivel": False, "preco_extra": "5.00"},
        headers=h,
    )
    assert r.json()["disponivel"] is False and r.json()["preco_extra"] == "5.00"

    r = await client.put(
        f"/api/admin/adicionais/{g['id']}/opcoes/ordem", json={"ids": ids[::-1]}, headers=h
    )
    assert r.status_code == 204
    grupos = (await client.get("/api/admin/adicionais", headers=h)).json()
    assert [o["nome"] for o in grupos[0]["opcoes"]] == ["Ovo", "Bacon"]

    assert (
        await client.delete(f"/api/admin/adicionais/opcoes/{ids[0]}", headers=h)
    ).status_code == 204
    grupos = (await client.get("/api/admin/adicionais", headers=h)).json()
    assert [o["nome"] for o in grupos[0]["opcoes"]] == ["Ovo"]


async def test_adicionais_e_sugestoes_do_produto(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    p = await criar_produto(db, loja, cat, "Burger")
    suco = await criar_produto(db, loja, cat, "Suco")
    batata = await criar_produto(db, loja, cat, "Batata")
    g1 = (await client.post("/api/admin/adicionais", json={"nome": "Ponto"}, headers=h)).json()
    g2 = (await client.post("/api/admin/adicionais", json={"nome": "Extras"}, headers=h)).json()

    r = await client.put(
        f"/api/admin/produtos/{p.id}/adicionais", json={"ids": [g2["id"], g1["id"]]}, headers=h
    )
    assert r.status_code == 200 and r.json()["grupo_ids"] == [g2["id"], g1["id"]]

    r = await client.put(
        f"/api/admin/produtos/{p.id}/sugestoes",
        json={"ids": [str(batata.id), str(suco.id)]},
        headers=h,
    )
    assert r.json()["sugestao_ids"] == [str(batata.id), str(suco.id)]

    r = await client.put(
        f"/api/admin/produtos/{p.id}/sugestoes", json={"ids": [str(p.id)]}, headers=h
    )
    assert r.status_code == 400 and r.json()["erro"] == "sugestao_invalida"

    r = await client.put(
        f"/api/admin/produtos/{p.id}/adicionais", json={"ids": [str(uuid.uuid4())]}, headers=h
    )
    assert r.status_code == 404 and r.json()["erro"] == "grupo_inexistente"

    # Excluir o grupo remove o vínculo; excluir o produto sugerido remove a sugestão.
    await client.delete(f"/api/admin/adicionais/{g1['id']}", headers=h)
    await client.delete(f"/api/admin/produtos/{batata.id}", headers=h)
    r = await client.get(f"/api/admin/produtos/{p.id}", headers=h)
    assert r.json()["grupo_ids"] == [g2["id"]]
    assert r.json()["sugestao_ids"] == [str(suco.id)]


# --- Permissões e isolamento -----------------------------------------------------------


@pytest.mark.parametrize("perfil", ["caixa", "atendente", "cozinha"])
async def test_perfis_operacionais_nao_editam_cardapio(
    client: AsyncClient, db: AsyncSession, perfil: str
):
    _, h = await dono_logado(client, db, perfil)
    assert (await client.get("/api/admin/categorias", headers=h)).status_code == 403
    r = await client.post("/api/admin/categorias", json={"nome": "X"}, headers=h)
    assert r.status_code == 403


async def test_gerente_edita_cardapio(client: AsyncClient, db: AsyncSession):
    _, h = await dono_logado(client, db, "gerente")
    r = await client.post("/api/admin/categorias", json={"nome": "X"}, headers=h)
    assert r.status_code == 201


async def test_nao_ve_nem_altera_cardapio_de_outra_loja(client: AsyncClient, db: AsyncSession):
    loja_a, h_a = await dono_logado(client, db)
    loja_b = await criar_loja(db)
    cat_b = await criar_categoria(db, loja_b, "Da B")
    prod_b = await criar_produto(db, loja_b, cat_b, "Produto B")
    cat_a = await criar_categoria(db, loja_a, "Da A")

    assert (await client.get("/api/admin/categorias", headers=h_a)).json()[0]["nome"] == "Da A"
    assert (await client.get("/api/admin/produtos", headers=h_a)).json() == []
    assert (await client.get(f"/api/admin/produtos/{prod_b.id}", headers=h_a)).status_code == 404
    r = await client.patch(f"/api/admin/produtos/{prod_b.id}", json={"preco": "0.01"}, headers=h_a)
    assert r.status_code == 404
    assert (
        await client.delete(f"/api/admin/categorias/{cat_b.id}", headers=h_a)
    ).status_code == 404

    # Criar produto da loja A apontando para categoria da loja B.
    r = await client.post(
        "/api/admin/produtos",
        json={"categoria_id": str(cat_b.id), "nome": "X", "preco": "1.00"},
        headers=h_a,
    )
    assert r.status_code == 404
    # Sugerir produto da loja B.
    prod_a = await criar_produto(db, loja_a, cat_a, "Produto A")
    r = await client.put(
        f"/api/admin/produtos/{prod_a.id}/sugestoes", json={"ids": [str(prod_b.id)]}, headers=h_a
    )
    assert r.status_code == 404

    await db.refresh(prod_b)
    assert str(prod_b.preco) == "20.00"


async def test_banco_impede_ligar_produto_a_categoria_de_outra_loja(db: AsyncSession):
    """Mesmo se a aplicação errar, a FK composta (loja_id, categoria_id) barra."""
    loja_a = await criar_loja(db)
    loja_b = await criar_loja(db)
    cat_b = await criar_categoria(db, loja_b)
    async with SessionLocal() as s:
        await ativar_loja(s, loja_a.id)
        s.add(Produto(loja_id=loja_a.id, categoria_id=cat_b.id, nome="X", preco=1))
        with pytest.raises(IntegrityError):
            await s.flush()


async def test_usuario_de_outra_loja_nao_acessa_mesmo_logado(client: AsyncClient, db: AsyncSession):
    loja_a = await criar_loja(db)
    loja_b = await criar_loja(db)
    cat_b = await criar_categoria(db, loja_b)
    dono_a = await criar_usuario(db, loja_a)
    h = await logar(client, loja_a, dono_a)
    r = await client.put("/api/admin/categorias/ordem", json={"ids": [str(cat_b.id)]}, headers=h)
    assert r.status_code == 400  # a categoria da B simplesmente não existe para a A
