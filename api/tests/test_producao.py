"""Balança por quilo e etiquetas de produção (API e agente local)."""

import argparse
import importlib.util
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fabrica import criar_categoria, criar_produto, criar_usuario, dono_logado, logar

_spec = importlib.util.spec_from_file_location(
    "agente", Path(__file__).resolve().parents[2] / "agente" / "rgcomanda_impressora.py"
)
agente = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agente)


async def _impressora(client, h, nome="Cozinha"):  # type: ignore[no-untyped-def]
    r = await client.post("/api/admin/impressoras", json={"nome": nome}, headers=h)
    assert r.status_code == 201, r.text
    return r.json(), {"Authorization": f"Bearer {r.json()['token']}"}


# --- Balança ---------------------------------------------------------------------------


async def test_peso_da_balanca_chega_no_lancamento(db: AsyncSession, client: AsyncClient) -> None:
    loja, h = await dono_logado(client, db)
    _, ha = await _impressora(client, h, "Caixa")
    atendente = await criar_usuario(db, loja, "atendente")
    hat = await logar(client, loja, atendente)

    r = await client.get("/api/atendente/balanca", headers=hat)
    assert r.status_code == 404 and r.json()["erro"] == "balanca_sem_leitura"

    r = await client.post(
        "/api/impressao/balanca", json={"peso_kg": "0.4567", "estavel": False}, headers=ha
    )
    assert r.status_code == 200, r.text
    r = await client.get("/api/atendente/balanca", headers=hat)
    assert r.status_code == 409 and r.json()["erro"] == "peso_instavel"

    await client.post("/api/impressao/balanca", json={"peso_kg": "0", "estavel": True}, headers=ha)
    assert (await client.get("/api/atendente/balanca", headers=hat)).json()["erro"] == "peso_zero"

    await client.post(
        "/api/impressao/balanca", json={"peso_kg": "0.4567", "estavel": True}, headers=ha
    )
    r = await client.get("/api/atendente/balanca", headers=hat)
    assert r.status_code == 200 and r.json()["peso_kg"] == "0.457"

    # Outra loja não lê o peso desta; token inválido não manda peso.
    outra, h2 = await dono_logado(client, db)
    assert (await client.get("/api/atendente/balanca", headers=h2)).status_code == 404
    r = await client.post(
        "/api/impressao/balanca",
        json={"peso_kg": "1"},
        headers={"Authorization": "Bearer rgci_invalido"},
    )
    assert r.status_code == 401
    # Cozinha não lança pedido, então não lê a balança.
    cozinha = await logar(client, loja, await criar_usuario(db, loja, "cozinha"))
    assert (await client.get("/api/atendente/balanca", headers=cozinha)).status_code == 403


def test_agente_le_protocolo_da_balanca() -> None:
    assert agente.interpretar_peso(b"\x0200452\x03") == (Decimal("0.452"), True)
    assert agente.interpretar_peso(b"lixo\x0201250\x03") == (Decimal("1.25"), True)
    assert agente.interpretar_peso(b"\x021.234\x03") == (Decimal("1.234"), True)
    assert agente.interpretar_peso(b"\x02IIIII\x03") == (None, False)
    assert agente.interpretar_peso(b"\x02SSSSS\x03") == (None, False)
    assert agente.interpretar_peso(b"sem moldura") == (None, False)
    b = agente.Balanca(None, "0,350")
    assert b.ler() == (Decimal("0.350"), True)


# --- Etiquetas -------------------------------------------------------------------------


async def test_etiqueta_do_produto_sai_na_impressora(db: AsyncSession, client: AsyncClient) -> None:
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    molho = await criar_produto(db, loja, cat, "Molho de tomate", validade_horas=72)
    coz = await logar(client, loja, await criar_usuario(db, loja, "cozinha"))
    imp1, h1 = await _impressora(client, h, "Cozinha")
    _, h2 = await _impressora(client, h, "Bar")

    preparo = datetime(2026, 12, 20, 9, 30, tzinfo=ZoneInfo("America/Sao_Paulo"))
    r = await client.post(
        "/api/painel/etiquetas",
        json={
            "produto_id": str(molho.id),
            "preparado_em": preparo.isoformat(),
            "conservacao": "Refrigerado 0 a 5 °C",
            "copias": 2,
        },
        headers=coz,
    )
    assert r.status_code == 201, r.text
    etq = r.json()
    assert etq["nome"] == "Molho de tomate"
    assert etq["preparo"] == "20/12/2026 09:30" and etq["validade"] == "23/12/2026 09:30"
    assert etq["responsavel"] == "Usuário cozinha" and etq["status"] == "pendente"

    # A primeira impressora que busca fica com a etiqueta; a outra não imprime de novo.
    lote = (await client.get("/api/impressao/etiquetas", headers=h1)).json()
    assert [e["id"] for e in lote["etiquetas"]] == [etq["id"]]
    assert (await client.get("/api/impressao/etiquetas", headers=h2)).json()["etiquetas"] == []
    r = await client.post(
        "/api/impressao/etiquetas/confirmar", json={"etiquetas": [etq["id"]]}, headers=h2
    )
    assert r.json()["confirmadas"] == 0
    r = await client.post(
        "/api/impressao/etiquetas/confirmar", json={"etiquetas": [etq["id"]]}, headers=h1
    )
    assert r.json()["confirmadas"] == 1
    assert (await client.get("/api/impressao/etiquetas", headers=h1)).json()["etiquetas"] == []

    lista = (await client.get("/api/painel/etiquetas", headers=coz)).json()
    assert lista["etiquetas"][0]["status"] == "impressa"
    assert {i["nome"] for i in lista["impressoras"]} == {"Cozinha", "Bar"}
    assert lista["produtos"] == [
        {"id": str(molho.id), "nome": "Molho de tomate", "validade_horas": 72}
    ]
    r = await client.post(f"/api/painel/etiquetas/{etq['id']}/reimprimir", headers=coz)
    assert r.json()["status"] == "pendente" and r.json()["impressora_id"] == imp1["id"]


async def test_etiqueta_avulsa_no_navegador_e_regras(db: AsyncSession, client: AsyncClient) -> None:
    loja, h = await dono_logado(client, db)
    r = await client.post(
        "/api/painel/etiquetas",
        json={"nome": "Arroz cozido", "validade_horas": 24, "no_navegador": True},
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "impressa" and r.json()["loja"] == loja.nome
    r = await client.post("/api/painel/etiquetas", json={"nome": "x"}, headers=h)
    assert r.json()["erro"] == "nome_invalido"
    r = await client.post(
        "/api/painel/etiquetas",
        json={"nome": "Futuro", "preparado_em": "2099-01-01T10:00:00-03:00"},
        headers=h,
    )
    assert r.json()["erro"] == "preparo_no_futuro"
    # Sem validade no produto nem na hora: 72 h.
    r = await client.post("/api/painel/etiquetas", json={"nome": "Caldo"}, headers=h)
    ini = datetime.fromisoformat(r.json()["preparado_em"])
    fim = datetime.fromisoformat(r.json()["validade_em"])
    assert (fim - ini).total_seconds() == 72 * 3600


def test_agente_monta_etiqueta(tmp_path: Path) -> None:
    etq = {
        "id": "e1",
        "nome": "Molho de tomate",
        "preparo": "20/12/2026 09:30",
        "validade": "23/12/2026 09:30",
        "conservacao": "Refrigerado",
        "lote": "L12",
        "responsavel": "Ana",
        "copias": 2,
    }
    dados = agente.montar_etiqueta(etq, colunas=32, loja="Pão Quente")
    assert dados.count(b"VALIDADE: 23/12/2026 09:30") == 2
    assert b"MOLHO DE TOMATE" in dados and b"Lote: L12" in dados

    class ApiFalsa:
        confirmadas: list[str] = []

        def etiquetas(self):  # type: ignore[no-untyped-def]
            return {"loja": "Pão Quente", "colunas": 32, "etiquetas": [etq]}

        def confirmar_etiquetas(self, ids):  # type: ignore[no-untyped-def]
            self.confirmadas = ids

    saida = tmp_path / "lp0"
    args = argparse.Namespace(tela=False, tcp=None, arquivo=str(saida), windows=None)
    api = ApiFalsa()
    assert agente.imprimir_etiquetas(api, args) == 1
    assert api.confirmadas == ["e1"] and b"Resp.: Ana" in saida.read_bytes()
