"""Custo e margem por produto pela ficha técnica, e CMV do período."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FichaTecnica, GrupoAdicional, Insumo, OpcaoAdicional, ProdutoGrupoAdicional
from tests.fabrica import chave, criar_loja, criar_usuario, logar
from tests.util_melhorias import cenario, pedir


async def test_custo_margem_e_cmv(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    pao = Insumo(loja_id=loja.id, nome="Pão", unidade="un", ultimo_custo=Decimal("1.50"), saldo=100)
    carne = Insumo(
        loja_id=loja.id, nome="Carne", unidade="kg", ultimo_custo=Decimal("40.00"), saldo=100
    )
    bacon = Insumo(
        loja_id=loja.id, nome="Bacon", unidade="kg", ultimo_custo=Decimal("50.00"), saldo=100
    )
    sem_custo = Insumo(loja_id=loja.id, nome="Lata", unidade="un", saldo=100)
    db.add_all([pao, carne, bacon, sem_custo])
    await db.flush()
    grupo = GrupoAdicional(loja_id=loja.id, nome="Extras", min_escolhas=0, max_escolhas=2)
    db.add(grupo)
    await db.flush()
    opcao = OpcaoAdicional(
        loja_id=loja.id, grupo_id=grupo.id, nome="Bacon", preco_extra=Decimal("4.00")
    )
    db.add_all(
        [opcao, ProdutoGrupoAdicional(loja_id=loja.id, produto_id=burger.id, grupo_id=grupo.id)]
    )
    await db.flush()
    db.add_all(
        [
            FichaTecnica(loja_id=loja.id, produto_id=burger.id, insumo_id=pao.id, quantidade=1),
            FichaTecnica(
                loja_id=loja.id,
                produto_id=burger.id,
                insumo_id=carne.id,
                quantidade=Decimal("0.15"),
            ),
            FichaTecnica(
                loja_id=loja.id, opcao_id=opcao.id, insumo_id=bacon.id, quantidade=Decimal("0.02")
            ),
            FichaTecnica(
                loja_id=loja.id, produto_id=refri.id, insumo_id=sem_custo.id, quantidade=1
            ),
        ]
    )
    await db.commit()

    await pedir(client, mesa, (burger, 2), (refri, 1))
    corpo = {"itens": [{"produto_id": str(burger.id), "quantidade": 1, "opcoes": [str(opcao.id)]}]}
    r = await client.post(f"/api/publico/{mesa.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text

    r = await client.get("/api/admin/margem", headers=h)
    assert r.status_code == 200, r.text
    dados = r.json()
    por_nome = {i["produto"]: i for i in dados["itens"]}
    b = por_nome["Burger"]
    # 1,50 + 0,15 × 40 = 7,50 de custo; preço 20,00.
    assert b["custo"] == "7.50" and b["custo_completo"] is True
    assert b["margem"] == "12.50" and b["margem_pct"] == "62.5" and b["cmv_pct"] == "37.5"
    assert b["vendidos"] == "3"
    # Receita 40 + 24 (com bacon); CMV 3 × 7,50 + 0,02 × 50 de bacon = 23,50.
    assert b["receita"] == "64.00" and b["cmv"] == "23.50" and b["lucro_bruto"] == "40.50"
    # Insumo sem custo: margem desconhecida, produto marcado.
    rf = por_nome["Refri"]
    assert rf["custo_completo"] is False and rf["margem"] is None
    assert dados["totais"]["produtos_sem_custo"] == 1
    assert dados["totais"]["receita"] == "70.50"

    r = await client.get("/api/admin/margem.csv", headers=h)
    assert r.status_code == 200 and "Burger;20,00;7,50;12,50" in r.text

    # Outra loja não vê.
    outra = await criar_loja(db, slug="outra-margem")
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono"))
    assert (await client.get("/api/admin/margem", headers=ho)).json()["itens"] == []
