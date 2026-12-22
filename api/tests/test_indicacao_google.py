"""Indique um amigo (bônus de cashback no primeiro pedido do indicado) e o
convite para avaliar a loja no Google depois de uma nota boa."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClienteFidelidade, MovimentoFidelidade
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir

FIDELIDADE = {
    "ativo": True,
    "pct": "5.00",
    "validade_dias": 90,
    "resgate_minimo": "5.00",
    "indicacao_bonus": "10.00",
}


async def _identificar(client: AsyncClient, mesa, telefone: str, codigo: str | None = None):  # type: ignore[no-untyped-def]
    corpo = {"telefone": telefone, "aceite": True}
    if codigo is not None:
        corpo["codigo_indicacao"] = codigo
    return await client.post(f"/api/publico/{mesa.qr_token}/fidelidade", json=corpo)


async def test_indique_um_amigo(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0")
    r = await client.put("/api/admin/fidelidade", json=FIDELIDADE, headers=h)
    assert r.status_code == 200, r.text and r.json()["indicacao_bonus"] == "10.00"
    await abrir_turno(client, h)

    # Ana compra e recebe o código dela.
    await pedir(client, mesa, (burger, 1))
    r = await _identificar(client, mesa, "62999990001")
    assert r.status_code == 200, r.text
    codigo = r.json()["fidelidade"]["codigo_indicacao"]
    assert len(codigo) == 6 and r.json()["fidelidade"]["indicacao_bonus"] == "10.00"
    await pagar_e_fechar(client, h, r.json()["id"])

    # Código errado avisa; Bruno entra com o código da Ana.
    await pedir(client, mesa, (burger, 2))
    r = await _identificar(client, mesa, "62999990002", "zzzzzz")
    assert r.status_code == 422 and r.json()["erro"] == "codigo_indicacao_invalido"
    r = await _identificar(client, mesa, "62999990002", codigo.lower())
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    ana = await db.scalar(
        select(ClienteFidelidade).where(ClienteFidelidade.telefone == "62999990001")
    )
    saldo_antes = ana.saldo
    await pagar_e_fechar(client, h, sid)
    await db.refresh(ana)
    assert ana.saldo == saldo_antes + Decimal("10.00")

    # Segunda conta do Bruno não paga de novo.
    await pedir(client, mesa, (burger, 1))
    r = await _identificar(client, mesa, "62999990002")
    await pagar_e_fechar(client, h, r.json()["id"])
    await db.refresh(ana)
    assert ana.saldo == saldo_antes + Decimal("10.00")
    n = await db.scalar(select(func.count()).where(MovimentoFidelidade.tipo == "indicacao"))
    assert n == 1
    bruno = await db.scalar(
        select(ClienteFidelidade).where(ClienteFidelidade.telefone == "62999990002")
    )
    assert bruno.indicado_por_id == ana.id and bruno.indicacao_creditada_em is not None

    # Cliente antigo não vira indicado (o código só vale no primeiro cadastro).
    await pedir(client, mesa, (burger, 1))
    r = await _identificar(client, mesa, "62999990001", bruno.codigo_indicacao)
    assert r.status_code == 200
    await db.refresh(ana)
    assert ana.indicado_por_id is None

    clientes = (await client.get("/api/admin/fidelidade/clientes", headers=h)).json()
    assert any(c["indicado"] for c in clientes)


async def test_codigo_some_sem_bonus(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client)
    await client.put(
        "/api/admin/fidelidade", json={**FIDELIDADE, "indicacao_bonus": "0"}, headers=h
    )
    await pedir(client, mesa, (burger, 1))
    r = await _identificar(client, mesa, "62999990003")
    assert r.json()["fidelidade"]["codigo_indicacao"] is None


async def test_convite_google(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client, perfil="dono")
    cfg = (await client.get("/api/admin/config", headers=h)).json()
    cfg.pop("pix_ativo")
    r = await client.put(
        "/api/admin/config",
        json={**cfg, "google_avaliacao_url": "https://exemplo.com/avaliar"},
        headers=h,
    )
    assert r.status_code == 422
    url = "https://g.page/r/abc123/review"
    r = await client.put(
        "/api/admin/config",
        json={**cfg, "google_avaliacao_url": url, "google_avaliacao_nota_minima": 4},
        headers=h,
    )
    assert r.status_code == 200, r.text

    await abrir_turno(client, h)
    ids = []
    for _ in range(2):
        p = await pedir(client, mesa, (burger, 1))
        await pagar_e_fechar(client, h, p["sessao"]["id"])
        ids.append(p["sessao"]["id"])
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/avaliacao", json={"sessao_id": ids[0], "nota": 5}
    )
    assert r.status_code == 201 and r.json()["google_url"] == url
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/avaliacao", json={"sessao_id": ids[1], "nota": 3}
    )
    assert r.status_code == 201 and r.json()["google_url"] is None
