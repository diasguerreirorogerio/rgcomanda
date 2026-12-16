"""Impressão térmica direta: impressoras com token, pedidos por setor, cada
pedido uma vez por impressora, reimprimir, token trocado/desativado,
isolamento e o ticket ESC/POS do agente local."""

import argparse
import importlib.util
from decimal import Decimal
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fabrica import (
    chave,
    criar_categoria,
    criar_ponto,
    criar_produto,
    criar_usuario,
    dono_logado,
    logar,
)

_spec = importlib.util.spec_from_file_location(
    "agente", Path(__file__).resolve().parents[2] / "agente" / "rgcomanda_impressora.py"
)
agente = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agente)


async def _cenario(client: AsyncClient, db: AsyncSession):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "X-Burger", preco=Decimal("20"))
    chope = await criar_produto(db, loja, cat, "Chope", preco=Decimal("12"), setor_preparo="bar")
    refri = await criar_produto(db, loja, cat, "Refri", preco=Decimal("6"), setor_preparo="nenhum")
    mesa = await criar_ponto(db, loja, "Mesa 07")
    return loja, h, mesa, burger, chope, refri


async def _impressora(client, h, **dados):  # type: ignore[no-untyped-def]
    r = await client.post("/api/admin/impressoras", json={"nome": "Cozinha", **dados}, headers=h)
    assert r.status_code == 201, r.text
    corpo = r.json()
    return corpo, {"Authorization": f"Bearer {corpo['token']}"}


async def _pedir(client, mesa, *itens, obs=None):  # type: ignore[no-untyped-def]
    corpo = {
        "itens": [{"produto_id": str(p.id), "quantidade": q} for p, q in itens],
        "observacao": obs,
    }
    r = await client.post(f"/api/publico/{mesa.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    return r.json()["pedido"]


async def test_fluxo_por_setor(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, mesa, burger, chope, refri = await _cenario(client, db)
    coz, hc = await _impressora(client, h, setores=["cozinha"])
    assert coz["token"].startswith("rgci_")
    bar, hb = await _impressora(client, h, nome="Bar", setores=["bar"], colunas=32)
    lista = (await client.get("/api/admin/impressoras", headers=h)).json()
    assert all("token" not in i for i in lista)

    p1 = await _pedir(client, mesa, (burger, "2"), (chope, "1"), obs="Sem cebola")
    await _pedir(client, mesa, (refri, "1"))  # só item sem preparo: ninguém imprime

    r = (await client.get("/api/impressao/pendentes", headers=hc)).json()
    assert r["loja"] == loja.nome and r["colunas"] == 48
    assert len(r["pedidos"]) == 1
    p = r["pedidos"][0]
    assert p["ponto"] == "Mesa 07" and p["observacao"] == "Sem cebola"
    assert [i["nome"] for i in p["itens"]] == ["X-Burger"]

    rb = (await client.get("/api/impressao/pendentes", headers=hb)).json()
    assert [i["nome"] for i in rb["pedidos"][0]["itens"]] == ["Chope"]

    # Enquanto não confirma, continua pendente (impressora sem papel, etc.).
    assert len((await client.get("/api/impressao/pendentes", headers=hc)).json()["pedidos"]) == 1
    r = await client.post(
        "/api/impressao/confirmar",
        json={"pedidos": [p1["id"]], "agente": {"versao": "1.0.0"}},
        headers=hc,
    )
    assert r.json() == {"confirmados": 1}
    assert (await client.get("/api/impressao/pendentes", headers=hc)).json()["pedidos"] == []
    # Confirmar de novo não duplica.
    await client.post("/api/impressao/confirmar", json={"pedidos": [p1["id"]]}, headers=hc)

    # Reimprimir pelo painel libera de novo.
    cozinha = await criar_usuario(db, loja, "cozinha", email="c@x.com")
    hk = await logar(client, loja, cozinha)
    r = await client.post(f"/api/painel/pedidos/{p1['id']}/reimprimir", headers=hk)
    assert r.status_code == 202
    assert len((await client.get("/api/impressao/pendentes", headers=hc)).json()["pedidos"]) == 1

    lista = (await client.get("/api/admin/impressoras", headers=h)).json()
    cz = next(i for i in lista if i["nome"] == "Cozinha")
    assert cz["ultimo_contato_em"] and cz["agente"] == {"versao": "1.0.0"}


async def test_aguardando_nao_imprime(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, mesa, burger, _, _ = await _cenario(client, db)
    loja.config = {**loja.config, "exigir_confirmacao_primeiro_pedido": True}
    await db.commit()
    _, hc = await _impressora(client, h)
    p = await _pedir(client, mesa, (burger, "1"))
    assert p["status"] == "aguardando_confirmacao"
    assert (await client.get("/api/impressao/pendentes", headers=hc)).json()["pedidos"] == []
    at = await criar_usuario(db, loja, "atendente", email="a@x.com")
    ha = await logar(client, loja, at)
    await client.post(f"/api/atendente/pedidos/{p['id']}/confirmar", headers=ha)
    assert len((await client.get("/api/impressao/pendentes", headers=hc)).json()["pedidos"]) == 1


async def test_token_trocado_desativado_e_isolamento(client: AsyncClient, db: AsyncSession) -> None:
    _, h, mesa, burger, _, _ = await _cenario(client, db)
    imp, hc = await _impressora(client, h)
    assert (await client.get("/api/impressao/pendentes", headers=hc)).status_code == 200
    r = await client.get("/api/impressao/pendentes", headers={"Authorization": "Bearer x"})
    assert r.status_code == 401
    novo = (await client.post(f"/api/admin/impressoras/{imp['id']}/token", headers=h)).json()
    assert (await client.get("/api/impressao/pendentes", headers=hc)).status_code == 401
    hn = {"Authorization": f"Bearer {novo['token']}"}
    assert (await client.get("/api/impressao/pendentes", headers=hn)).status_code == 200
    await client.patch(f"/api/admin/impressoras/{imp['id']}", json={"ativo": False}, headers=h)
    assert (await client.get("/api/impressao/pendentes", headers=hn)).status_code == 401
    await client.patch(f"/api/admin/impressoras/{imp['id']}", json={"ativo": True}, headers=h)

    # Outra loja: não vê nem confirma pedidos desta.
    p = await _pedir(client, mesa, (burger, "1"))
    _, h2 = await dono_logado(client, db)
    assert (await client.get("/api/admin/impressoras", headers=h2)).json() == []
    _, ho = await _impressora(client, h2, nome="Outra")
    assert (await client.get("/api/impressao/pendentes", headers=ho)).json()["pedidos"] == []
    r = await client.post("/api/impressao/confirmar", json={"pedidos": [p["id"]]}, headers=ho)
    assert r.json() == {"confirmados": 0}
    assert len((await client.get("/api/impressao/pendentes", headers=hn)).json()["pedidos"]) == 1
    r = await client.delete(f"/api/admin/impressoras/{imp['id']}", headers=h2)
    assert r.status_code == 404


# --- Agente local --------------------------------------------------------------------


PEDIDO = {
    "id": "p1",
    "numero": 7,
    "hora": "15/12 14:05",
    "ponto": "Pedido online",
    "tipo_ponto": "online",
    "origem": "online",
    "nome_cliente": "Bruno",
    "entrega": {
        "modalidade": "entrega",
        "nome": "Bruno",
        "telefone": "62988887777",
        "endereco": "Rua 10, 123",
        "complemento": "Apto 4",
        "bairro": "Setor Bueno",
    },
    "observacao": "Caprichar",
    "itens": [
        {
            "nome": "X-Burger",
            "quantidade": "2",
            "unidade": "un",
            "adicionais": ["Bacon", "Ovo"],
            "observacao": "Sem cebola",
            "setor": "cozinha",
        },
        {
            "nome": "Queijo",
            "quantidade": "0.350",
            "unidade": "kg",
            "adicionais": [],
            "observacao": None,
            "setor": "balcao",
        },
    ],
}


def test_ticket_escpos() -> None:
    dados = agente.montar_ticket(PEDIDO, colunas=48, loja="Pão Quente")
    assert dados.startswith(b"\x1b@\x1bt\x03")  # inicia e escolhe PC860
    assert dados.endswith(b"\x1dV\x42\x00")  # corta o papel
    texto = dados.decode("cp860")
    for trecho in (
        "Pão Quente",
        "BALCÃO / COZINHA",
        "ENTREGA",
        "Pedido #007 · 15/12 14:05",
        "2x X-Burger",
        "  + Bacon",
        "  OBS: Sem cebola",
        "0,350 kg Queijo",
        "OBS DO PEDIDO: Caprichar",
        "Rua 10, 123, Apto 4",
        "Setor Bueno",
    ):
        assert trecho in texto, trecho
    # Nenhuma linha passa da largura do papel.
    for linha in texto.split("\n"):
        visivel = "".join(ch for ch in linha if ch.isprintable())
        assert len(visivel) <= 48 + 4  # sobra para os códigos de controle imprimíveis


def test_quebra_de_linha() -> None:
    assert agente._quebrar("um dois tres quatro", 9) == ["um dois", "tres", "quatro"]
    assert agente._quebrar("abcdefghijkl", 5) == ["abcde", "fghij", "kl"]
    assert agente._codificar("ação ✓") == "ação ".encode("cp860") + b"?"


def test_rodada_imprime_e_confirma(tmp_path: Path) -> None:
    saida = tmp_path / "impressora.bin"

    class ApiFalsa:
        confirmados: list[str] = []

        def pendentes(self):  # type: ignore[no-untyped-def]
            return {"loja": "Loja", "colunas": 32, "pedidos": [PEDIDO]}

        def confirmar(self, ids):  # type: ignore[no-untyped-def]
            self.confirmados = ids

    args = argparse.Namespace(tela=False, tcp=None, arquivo=str(saida), windows=None, uma_vez=True)
    api = ApiFalsa()
    assert agente.rodada(api, args) == 1
    assert api.confirmados == ["p1"]
    assert b"X-Burger" in saida.read_bytes()

    # Impressora fora do ar: não confirma, tenta de novo depois.
    args.arquivo = str(tmp_path / "nao-existe" / "lp0")
    api = ApiFalsa()
    assert agente.rodada(api, args) == 0
    assert api.confirmados == []
