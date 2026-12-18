"""Avaliação depois da conta."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Sessao
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir


async def test_avaliar_conta_fechada(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    await abrir_turno(client, h)
    criado = await pedir(client, mesa, (burger, "1"))
    sid = criado["sessao"]["id"]
    url = f"/api/publico/{mesa.qr_token}/avaliacao"

    r = await client.post(url, json={"sessao_id": sid, "nota": 5})
    assert r.status_code == 409 and r.json()["erro"] == "conta_aberta"

    await pagar_e_fechar(client, h, sid)
    r = await client.post(url, json={"sessao_id": sid, "nota": 6})
    assert r.status_code == 422
    r = await client.post(url, json={"sessao_id": sid, "nota": 4, "comentario": " Burger ótimo "})
    assert r.status_code == 201, r.text
    r = await client.post(url, json={"sessao_id": sid, "nota": 1})
    assert r.status_code == 409 and r.json()["erro"] == "ja_avaliada"

    # Segunda conta, nota 2.
    criado = await pedir(client, mesa, (refri, "1"))
    sid2 = criado["sessao"]["id"]
    await pagar_e_fechar(client, h, sid2)
    r = await client.post(url, json={"sessao_id": sid2, "nota": 2})
    assert r.status_code == 201, r.text

    r = await client.get("/api/admin/avaliacoes", headers=h)
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["resumo"]["total"] == 2
    assert corpo["resumo"]["media"] == 3.0
    assert corpo["resumo"]["por_nota"]["4"] == 1
    assert corpo["avaliacoes"][1]["comentario"] == "Burger ótimo"
    assert corpo["avaliacoes"][0]["ponto"] == "Mesa 01"
    r = await client.get("/api/admin/avaliacoes?nota=4", headers=h)
    assert len(r.json()["avaliacoes"]) == 1


async def test_avaliacao_fora_do_prazo_ou_de_outro_ponto(
    db: AsyncSession, client: AsyncClient
) -> None:
    from tests.fabrica import criar_ponto

    loja, h, _, cat, burger, refri, mesa = await cenario(db, client)
    outra = await criar_ponto(db, loja, "Mesa 02")
    await abrir_turno(client, h)
    criado = await pedir(client, mesa, (burger, "1"))
    sid = criado["sessao"]["id"]
    await pagar_e_fechar(client, h, sid)

    r = await client.post(
        f"/api/publico/{outra.qr_token}/avaliacao", json={"sessao_id": sid, "nota": 5}
    )
    assert r.status_code == 404

    sessao = await db.scalar(select(Sessao).where(Sessao.id == sid))
    sessao.fechada_em = datetime.now(UTC) - timedelta(hours=13)
    await db.commit()
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/avaliacao", json={"sessao_id": sid, "nota": 5}
    )
    assert r.status_code == 409 and r.json()["erro"] == "avaliacao_expirada"
