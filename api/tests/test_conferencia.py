"""Conferência de cartões e repasses: previsto (vendas × taxa, no prazo) contra
o recebido lançado à mão ou por CSV."""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fabrica import criar_loja, criar_usuario, logar
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir

TAXAS = {
    "credito": {"taxa_pct": "3.00", "prazo_dias": 30},
    "debito": {"taxa_pct": "1.50", "prazo_dias": 1},
    "voucher": {"taxa_pct": "0", "prazo_dias": 30},
    "cartao_online": {"taxa_pct": "0", "prazo_dias": 30},
    "ifood": {"taxa_pct": "12", "prazo_dias": 7},
    "app_delivery": {"taxa_pct": "0", "prazo_dias": 30},
}


async def test_conferencia(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client, taxa_servico_pct="0")
    r = await client.get("/api/admin/conferencia/taxas", headers=h)
    assert r.json()["credito"] == {"taxa_pct": "0.00", "prazo_dias": 30, "nome": "Crédito"}
    r = await client.put("/api/admin/conferencia/taxas", json=TAXAS, headers=h)
    assert r.status_code == 200, r.text and r.json()["debito"]["taxa_pct"] == "1.50"

    await abrir_turno(client, h)
    p = await pedir(client, mesa, (burger, 5))  # 100,00 no crédito
    await pagar_e_fechar(client, h, p["sessao"]["id"], metodo="credito")
    p = await pedir(client, mesa, (burger, 2))  # 40,00 no débito
    await pagar_e_fechar(client, h, p["sessao"]["id"], metodo="debito")
    p = await pedir(client, mesa, (refri, 2))  # dinheiro não entra
    await pagar_e_fechar(client, h, p["sessao"]["id"])

    hoje = datetime.now(ZoneInfo(loja.fuso)).date()
    d_debito, d_credito = hoje + timedelta(days=1), hoje + timedelta(days=30)
    r = await client.post(
        "/api/admin/conferencia/repasses",
        json={"data": d_debito.isoformat(), "origem": "debito", "valor": "39.40"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    csv = f"data;valor;forma;descricao\n{d_credito:%d/%m/%Y};95,00;Crédito;extrato\n"
    r = await client.post("/api/admin/conferencia/repasses/csv", json={"csv": csv}, headers=h)
    assert r.status_code == 201 and r.json()["importados"] == 1, r.text

    q = {"de": hoje.isoformat(), "ate": (hoje + timedelta(days=31)).isoformat()}
    dados = (await client.get("/api/admin/conferencia", params=q, headers=h)).json()
    linhas = {(x["data"], x["origem"]): x for x in dados["linhas"]}
    deb = linhas[(d_debito.isoformat(), "debito")]
    assert deb["bruto"] == "40.00" and deb["taxa"] == "0.60" and deb["liquido_previsto"] == "39.40"
    assert deb["recebido"] == "39.40" and deb["confere"] is True
    cred = linhas[(d_credito.isoformat(), "credito")]
    assert cred["liquido_previsto"] == "97.00" and cred["diferenca"] == "-2.00"
    assert cred["confere"] is False and dados["divergencias"] == 1
    assert {t["origem"] for t in dados["totais"]} == {"credito", "debito"}

    r = await client.get("/api/admin/conferencia.csv", params=q, headers=h)
    assert r.status_code == 200 and "Débito;1;40,00;0,60;39,40;39,40;0,00" in r.text

    # Apagar um lançamento errado.
    rid = next(x["id"] for x in dados["repasses"] if x["origem"] == "credito")
    assert (
        await client.delete(f"/api/admin/conferencia/repasses/{rid}", headers=h)
    ).status_code == 204
    dados = (await client.get("/api/admin/conferencia", params=q, headers=h)).json()
    assert len(dados["repasses"]) == 1

    # Outra loja não vê nem apaga.
    outra = await criar_loja(db, slug="outra-conf")
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono"))
    assert (await client.get("/api/admin/conferencia", params=q, headers=ho)).json()["linhas"] == []
    rid = dados["repasses"][0]["id"]
    assert (
        await client.delete(f"/api/admin/conferencia/repasses/{rid}", headers=ho)
    ).status_code == 404


async def test_csv_invalido(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, *_ = await cenario(db, client)
    r = await client.post(
        "/api/admin/conferencia/repasses/csv",
        json={"csv": "01/12/2026;abc;debito\n2026-12-02;10,00\n"},
        headers=h,
    )
    assert r.status_code == 422 and r.json()["detalhes"]["linhas"] == [1, 2]
    # Sem a coluna de forma, usa a informada.
    r = await client.post(
        "/api/admin/conferencia/repasses/csv",
        json={"csv": "2026-12-02,1234.56\n03/12/2026,-10\n", "origem": "ifood"},
        headers=h,
    )
    assert r.status_code == 201 and r.json()["importados"] == 2
    q = {"de": "2026-12-01", "ate": "2026-12-05"}
    dados = (await client.get("/api/admin/conferencia", params=q, headers=h)).json()
    assert [x["valor"] for x in dados["repasses"]] == ["1234.56", "-10.00"]
    assert date.fromisoformat(dados["repasses"][1]["data"]) == date(2026, 12, 3)
