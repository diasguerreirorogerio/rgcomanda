"""Previsão de vendas por dia da semana, com folga e insumos da ficha técnica."""

import uuid
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FichaTecnica, Insumo, Pedido
from tests.util_melhorias import cenario, pedir


async def _pedido_em(db: AsyncSession, client: AsyncClient, mesa, quando: datetime, *itens) -> None:  # type: ignore[no-untyped-def]
    p = await pedir(client, mesa, *itens)
    await db.execute(
        update(Pedido).where(Pedido.id == uuid.UUID(p["pedido"]["id"])).values(criado_em=quando)
    )
    await db.commit()


async def test_previsao(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client)
    pao = Insumo(loja_id=loja.id, nome="Pão", unidade="un", saldo=Decimal("1000"))
    db.add(pao)
    await db.flush()
    db.add(FichaTecnica(loja_id=loja.id, produto_id=burger.id, insumo_id=pao.id, quantidade=2))
    await db.commit()

    fuso = ZoneInfo(loja.fuso)
    alvo = datetime.now(fuso).date() + timedelta(days=7)

    def meio_dia(semanas: int) -> datetime:
        d = alvo - timedelta(weeks=semanas)
        return datetime.combine(d, time(12), fuso).astimezone(UTC)

    # Três dos mesmos dias da semana com vendas (10, 20, 30 burgers); um dia
    # fechado não conta. Outro dia da semana também não entra.
    for semanas, qtd in ((1, 10), (2, 20), (4, 30)):
        await _pedido_em(db, client, mesa, meio_dia(semanas), (burger, qtd))
    await _pedido_em(db, client, mesa, meio_dia(1), (refri, 3))
    await _pedido_em(db, client, mesa, meio_dia(1) - timedelta(days=1), (burger, 99))

    r = await client.get(
        "/api/admin/previsao",
        params={"data": alvo.isoformat(), "semanas": 4, "margem_pct": 10},
        headers=h,
    )
    assert r.status_code == 200, r.text
    dados = r.json()
    assert len(dados["dias_considerados"]) == 3
    itens = {i["produto"]: i for i in dados["itens"]}
    # Média 20, mais 10%: 22.
    assert itens["Burger"]["media"] == "20" and itens["Burger"]["sugerido"] == "22"
    assert itens["Burger"]["minimo"] == "10" and itens["Burger"]["maximo"] == "30"
    # Refri só vendeu num dos três dias: média 1, com folga 2.
    assert itens["Refri"]["sugerido"] == "2"
    [ins] = dados["insumos"]
    assert ins["insumo"] == "Pão" and ins["necessario"] == "44" and ins["falta"] == "0"

    r = await client.get(
        "/api/admin/previsao.csv", params={"data": alvo.isoformat(), "semanas": 4}, headers=h
    )
    assert r.status_code == 200 and "Burger" in r.text

    # Sem histórico: lista vazia, sem erro.
    r = await client.get(
        "/api/admin/previsao",
        params={"data": (alvo + timedelta(days=1)).isoformat(), "semanas": 2},
        headers=h,
    )
    assert r.json()["itens"] == [] and r.json()["dias_considerados"] == []
