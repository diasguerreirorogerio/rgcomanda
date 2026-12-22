"""Ponto dos funcionários: marcar entrada e saída, toque duplo, ajuste e
cancelamento pelo gerente, horas no relatório e isolamento."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PontoRegistro
from tests.fabrica import criar_loja, criar_usuario, logar


async def test_marcar_e_relatorio(db: AsyncSession, client: AsyncClient) -> None:
    loja = await criar_loja(db)
    gerente = await criar_usuario(db, loja, "gerente")
    hg = await logar(client, loja, gerente)
    cozinha = await criar_usuario(db, loja, "cozinha", email="coz@x.com")
    hc = await logar(client, loja, cozinha)

    r = await client.get("/api/ponto", headers=hc)
    assert r.status_code == 200 and r.json()["proximo"] == "entrada"
    r = await client.post("/api/ponto", json={"tipo": "entrada"}, headers=hc)
    assert r.status_code == 201, r.text
    assert r.json()["registro"]["tipo"] == "entrada" and r.json()["trabalhando"] is True
    # Toque duplo logo em seguida.
    r = await client.post("/api/ponto", json={}, headers=hc)
    assert r.status_code == 409 and r.json()["erro"] == "ponto_repetido"

    # Entrada de 2 h atrás; a tela velha ainda mostrava "entrada": recusa.
    await db.execute(
        update(PontoRegistro)
        .where(PontoRegistro.usuario_id == cozinha.id)
        .values(registrado_em=datetime.now(UTC) - timedelta(hours=2))
    )
    await db.commit()
    r = await client.post("/api/ponto", json={"tipo": "entrada"}, headers=hc)
    assert r.status_code == 409 and r.json()["detalhes"]["proximo"] == "saida"
    r = await client.post("/api/ponto", json={"tipo": "saida"}, headers=hc)
    assert r.status_code == 201 and r.json()["proximo"] == "entrada"

    # Para o relatório: entrada às 8h e saída às 12h30 de ontem (fuso da loja).
    fuso = ZoneInfo(loja.fuso)
    hoje = datetime.now(fuso).date() - timedelta(days=1)
    oito = datetime.combine(hoje, time(8), fuso).astimezone(UTC)
    for tipo, quando in (("entrada", oito), ("saida", oito + timedelta(hours=4, minutes=30))):
        await db.execute(
            update(PontoRegistro)
            .where(PontoRegistro.usuario_id == cozinha.id, PontoRegistro.tipo == tipo)
            .values(registrado_em=quando)
        )
    await db.commit()

    # Cozinha não vê o relatório; gerente vê 4:30.
    assert (await client.get("/api/admin/ponto", headers=hc)).status_code == 403
    q = {"de": hoje.isoformat(), "ate": hoje.isoformat()}
    dados = (await client.get("/api/admin/ponto", params=q, headers=hg)).json()
    [f] = dados["funcionarios"]
    assert f["usuario"] == cozinha.nome and f["total_horas"] == "4:30" and f["pendencias"] == 0

    # Esqueceu a volta do almoço: gerente lança entrada às 13h, fica pendente
    # sem saída até ajustar a saída às 17h.
    r = await client.post(
        "/api/admin/ponto/ajustes",
        json={
            "usuario_id": str(cozinha.id),
            "tipo": "entrada",
            "registrado_em": (oito + timedelta(hours=5)).isoformat(),
            "motivo": "Esqueceu de marcar a volta",
        },
        headers=hg,
    )
    assert r.status_code == 201, r.text and r.json()["origem"] == "ajuste"
    r = await client.post(
        "/api/admin/ponto/ajustes",
        json={
            "usuario_id": str(cozinha.id),
            "tipo": "saida",
            "registrado_em": (oito + timedelta(hours=9)).isoformat(),
            "motivo": "Saída informada pela equipe",
        },
        headers=hg,
    )
    assert r.status_code == 201
    dados = (await client.get("/api/admin/ponto", params=q, headers=hg)).json()
    assert dados["funcionarios"][0]["total_horas"] == "8:30"

    # Cancelar a saída das 17h: o turno da tarde fica pendente.
    ultimo = next(x for x in dados["registros"] if x["motivo"] == "Saída informada pela equipe")
    r = await client.post(
        f"/api/admin/ponto/{ultimo['id']}/cancelar", json={"motivo": "Horário errado"}, headers=hg
    )
    assert r.status_code == 200 and r.json()["cancelado"] is True
    r = await client.post(
        f"/api/admin/ponto/{ultimo['id']}/cancelar", json={"motivo": "De novo"}, headers=hg
    )
    assert r.status_code == 409
    dados = (await client.get("/api/admin/ponto", params=q, headers=hg)).json()
    assert dados["funcionarios"][0]["total_horas"] == "4:30"
    # Registro cancelado continua na lista (nada some).
    assert any(x["cancelado"] for x in dados["registros"])

    r = await client.get("/api/admin/ponto.csv", params=q, headers=hg)
    assert r.status_code == 200 and "08:00 12:30 13:00" in r.text

    # Ajuste no futuro não vale; motivo é obrigatório.
    r = await client.post(
        "/api/admin/ponto/ajustes",
        json={
            "usuario_id": str(cozinha.id),
            "tipo": "entrada",
            "registrado_em": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            "motivo": "teste",
        },
        headers=hg,
    )
    assert r.status_code == 422

    # Outra loja: não ajusta funcionário daqui nem vê o relatório.
    outra = await criar_loja(db, slug="outra-ponto")
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono"))
    assert (await client.get("/api/admin/ponto", params=q, headers=ho)).json()["funcionarios"] == []
    r = await client.post(
        "/api/admin/ponto/ajustes",
        json={
            "usuario_id": str(cozinha.id),
            "tipo": "entrada",
            "registrado_em": oito.isoformat(),
            "motivo": "tentativa",
        },
        headers=ho,
    )
    assert r.status_code == 404
