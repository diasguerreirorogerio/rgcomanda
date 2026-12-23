"""Fornecedores, contas a pagar ligadas à entrada de estoque e sugestão de compra."""

from datetime import timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import MovimentoEstoque
from tests.fabrica import criar_usuario, dono_logado, hoje_na_loja, logar


async def _insumo(client: AsyncClient, h: dict[str, str], nome: str, **extra: str) -> str:
    r = await client.post("/api/admin/estoque/insumos", json={"nome": nome, **extra}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _fornecedor(client: AsyncClient, h: dict[str, str], nome: str = "Atacado Bom") -> str:
    r = await client.post(
        "/api/admin/fornecedores",
        json={"nome": nome, "documento": "12.345.678/0001-90", "email": "Vendas@Bom.com"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_fornecedores_cadastro(client: AsyncClient, db: AsyncSession) -> None:
    loja, h = await dono_logado(client, db)
    fid = await _fornecedor(client, h)
    r = await client.get("/api/admin/fornecedores", headers=h)
    assert [f["nome"] for f in r.json()] == ["Atacado Bom"]
    assert r.json()[0]["documento"] == "12345678000190"
    assert r.json()[0]["email"] == "vendas@bom.com"

    r = await client.post("/api/admin/fornecedores", json={"nome": "atacado bom"}, headers=h)
    assert r.status_code == 409 and r.json()["erro"] == "nome_em_uso"
    r = await client.post(
        "/api/admin/fornecedores", json={"nome": "Outro", "documento": "123"}, headers=h
    )
    assert r.status_code == 422

    r = await client.put(
        f"/api/admin/fornecedores/{fid}", json={"nome": "Atacado Bom", "ativo": False}, headers=h
    )
    assert r.status_code == 200 and r.json()["ativo"] is False

    # Atendente não entra; outra loja não vê.
    atendente = await criar_usuario(db, loja, "atendente")
    ha = await logar(client, loja, atendente)
    assert (await client.get("/api/admin/fornecedores", headers=ha)).status_code == 403
    _, h2 = await dono_logado(client, db)
    assert (await client.get("/api/admin/fornecedores", headers=h2)).json() == []
    r = await client.put(f"/api/admin/fornecedores/{fid}", json={"nome": "X X"}, headers=h2)
    assert r.status_code == 404


async def test_compra_gera_conta_e_entra_no_estoque(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await dono_logado(client, db)
    fid = await _fornecedor(client, h)
    pao = await _insumo(client, h, "Pão")
    carne = await _insumo(client, h, "Carne", unidade="kg")
    venc = (hoje_na_loja() + timedelta(days=10)).isoformat()

    r = await client.post(
        "/api/admin/compras",
        json={
            "fornecedor_id": fid,
            "documento": "NF 123",
            "vencimento": venc,
            "itens": [
                {"insumo_id": pao, "quantidade": "50", "custo": "40.00"},
                {"insumo_id": carne, "quantidade": "5", "custo": "200.00"},
            ],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    conta = r.json()["conta"]
    assert conta["valor"] == "240.00" and conta["status"] == "aberta"
    assert conta["vencimento"] == venc and conta["fornecedor"]["nome"] == "Atacado Bom"
    assert {i["insumo"]: i["quantidade"] for i in conta["itens"]} == {"Pão": "50", "Carne": "5"}

    insumos = {
        i["nome"]: i for i in (await client.get("/api/admin/estoque/insumos", headers=h)).json()
    }
    assert insumos["Pão"]["saldo"] == "50"
    assert insumos["Pão"]["ultimo_custo"] == "0.8000"
    assert insumos["Carne"]["ultimo_custo"] == "40.0000"
    assert insumos["Carne"]["fornecedor_id"] == fid

    movs = (await db.scalars(select(MovimentoEstoque))).all()
    assert {str(m.conta_pagar_id) for m in movs if m.tipo == "entrada"} == {conta["id"]}

    r = await client.get("/api/admin/contas-pagar", headers=h)
    assert r.json()["totais"]["em_aberto"] == "240.00"
    assert r.json()["totais"]["proximos_7_dias"] == "0.00"

    r = await client.post(
        f"/api/admin/contas-pagar/{conta['id']}/pagar", json={"forma_pagamento": "Pix"}, headers=h
    )
    assert r.status_code == 200 and r.json()["status"] == "paga"
    r = await client.post(
        f"/api/admin/contas-pagar/{conta['id']}/pagar", json={"forma_pagamento": "Pix"}, headers=h
    )
    assert r.status_code == 409

    # Compra já paga precisa da forma; insumo repetido não passa.
    item = {"insumo_id": pao, "quantidade": "1", "custo": "1.00"}
    r = await client.post("/api/admin/compras", json={"itens": [item], "pago": True}, headers=h)
    assert r.status_code == 422 and r.json()["erro"] == "forma_obrigatoria"
    r = await client.post("/api/admin/compras", json={"itens": [item, item]}, headers=h)
    assert r.status_code == 422 and r.json()["erro"] == "insumo_repetido"

    # Paga à vista: nasce paga. Sem custo: só entra no estoque, sem conta.
    r = await client.post(
        "/api/admin/compras",
        json={"itens": [item], "pago": True, "forma_pagamento": "Dinheiro"},
        headers=h,
    )
    assert r.json()["conta"]["status"] == "paga"
    r = await client.post(
        "/api/admin/compras",
        json={"itens": [{"insumo_id": pao, "quantidade": "2"}]},
        headers=h,
    )
    assert r.status_code == 201 and r.json()["conta"] is None
    assert r.json()["insumos"][0]["saldo"] == "53"


async def test_contas_avulsas_vencidas_e_cancelamento(
    client: AsyncClient, db: AsyncSession
) -> None:
    _, h = await dono_logado(client, db)
    ontem = (hoje_na_loja() - timedelta(days=2)).isoformat()
    r = await client.post(
        "/api/admin/contas-pagar",
        json={"descricao": "Conta de luz", "valor": "310.50", "vencimento": ontem},
        headers=h,
    )
    assert r.status_code == 201, r.text
    luz = r.json()
    assert luz["vencida"] is True

    r = await client.post(
        "/api/admin/contas-pagar",
        json={
            "descricao": "Gás",
            "valor": "120",
            "vencimento": (hoje_na_loja() + timedelta(days=3)).isoformat(),
        },
        headers=h,
    )
    gas = r.json()

    r = await client.get("/api/admin/contas-pagar?status=vencidas", headers=h)
    assert [c["descricao"] for c in r.json()["contas"]] == ["Conta de luz"]
    totais = r.json()["totais"]
    assert totais == {"em_aberto": "430.50", "vencido": "310.50", "proximos_7_dias": "120.00"}

    r = await client.put(
        f"/api/admin/contas-pagar/{gas['id']}",
        json={"descricao": "Gás de cozinha", "valor": "125.00", "vencimento": gas["vencimento"]},
        headers=h,
    )
    assert r.json()["descricao"] == "Gás de cozinha" and r.json()["valor"] == "125.00"

    r = await client.post(f"/api/admin/contas-pagar/{gas['id']}/cancelar", headers=h)
    assert r.json()["status"] == "cancelada"
    r = await client.put(
        f"/api/admin/contas-pagar/{gas['id']}",
        json={"descricao": "Gás", "valor": "1", "vencimento": gas["vencimento"]},
        headers=h,
    )
    assert r.status_code == 409


async def test_sugestao_de_compra_pelo_consumo(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await dono_logado(client, db)
    fid = await _fornecedor(client, h)
    pao = await _insumo(client, h, "Pão", estoque_minimo="5")
    sal = await _insumo(client, h, "Sal", unidade="kg")
    parado = await _insumo(client, h, "Guardanapo")

    await client.post(
        "/api/admin/compras",
        json={
            "fornecedor_id": fid,
            "itens": [
                {"insumo_id": pao, "quantidade": "40", "custo": "20.00"},
                {"insumo_id": parado, "quantidade": "100", "custo": "10.00"},
            ],
        },
        headers=h,
    )
    await client.post(
        f"/api/admin/estoque/insumos/{sal}/movimentos",
        json={"tipo": "entrada", "quantidade": "1"},
        headers=h,
    )
    # 28 pães e 1,4 kg de sal saíram nas últimas 4 semanas: 1 pão e 0,05 kg por dia.
    for ins, qtd in ((pao, "28"), (sal, "0.9")):
        r = await client.post(
            f"/api/admin/estoque/insumos/{ins}/movimentos",
            json={"tipo": "perda", "quantidade": qtd, "motivo": "consumo"},
            headers=h,
        )
        assert r.status_code == 201, r.text
    await client.post(
        f"/api/admin/estoque/insumos/{sal}/movimentos",
        json={"tipo": "entrada", "quantidade": "1"},
        headers=h,
    )
    r = await client.post(
        f"/api/admin/estoque/insumos/{sal}/movimentos",
        json={"tipo": "perda", "quantidade": "0.5", "motivo": "consumo"},
        headers=h,
    )

    r = await client.get("/api/admin/estoque/sugestao-compra?semanas=4&dias=10", headers=h)
    assert r.status_code == 200, r.text
    itens = {i["insumo"]: i for i in r.json()["itens"]}
    # Pão: saldo 12, consumo 1/dia, 10 dias + mínimo 5 = 15 → comprar 3.
    assert itens["Pão"]["sugerido"] == "3" and itens["Pão"]["dias_restantes"] == 12
    assert itens["Pão"]["custo_estimado"] == "1.50"
    assert itens["Pão"]["fornecedor"] == "Atacado Bom"
    # Sal: saldo 0,6 kg, consumo 0,05/dia, 10 dias = 0,5 → nada a comprar.
    assert "Sal" not in itens and "Guardanapo" not in itens
    assert r.json()["custo_estimado"] == "1.50"

    r = await client.get("/api/admin/estoque/sugestao-compra.csv?dias=30", headers=h)
    assert r.status_code == 200 and "text/csv" in r.headers["content-type"]
    linhas = r.text.lstrip("\ufeff").strip().splitlines()
    assert linhas[0].startswith("fornecedor;insumo")
    assert any(linha.startswith(";Sal;kg;0,6;") for linha in linhas)
    assert Decimal(next(x for x in linhas if ";Pão;" in x).split(";")[5].replace(",", ".")) == 23
