"""Mais pedidos, recado interno da mesa, aviso de sangria e tempo sem pedir."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Pedido, Produto, Sessao
from app.services.sessao import DIAS_RETENCAO_NOME, expirar_sessoes_inativas
from tests.fabrica import criar_ponto
from tests.util_melhorias import abrir_turno, cenario, conta, pedir


async def _mais(client: AsyncClient, mesa) -> list[str]:  # type: ignore[no-untyped-def]
    r = await client.get(f"/api/publico/{mesa.qr_token}/cardapio")
    assert r.status_code == 200 and "ranking" not in r.json()
    return r.json()["mais_pedidos"]


async def test_mais_pedidos(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client, perfil="dono")
    for _ in range(3):
        await pedir(client, mesa, (burger, "1"))
    # Muita quantidade num pedido só não conta como "mais pedido".
    await pedir(client, mesa, (refri, "9"))
    assert await _mais(client, mesa) == []  # desligado por padrão

    cfg = (await client.get("/api/admin/config", headers=h)).json()
    cfg.pop("pix_ativo")
    r = await client.put("/api/admin/config", json={**cfg, "mostrar_mais_pedidos": True}, headers=h)
    assert r.status_code == 200, r.text
    # Salvar limpa o cache: vale na hora.
    assert await _mais(client, mesa) == [str(burger.id)]

    # Esgotado sai da lista; destaque não repete.
    for campos in ({"disponivel": False}, {"disponivel": True, "destaque": True}):
        r = await client.patch(f"/api/admin/produtos/{burger.id}", json=campos, headers=h)
        assert r.status_code == 200, r.text
        assert await _mais(client, mesa) == []
    # Pedido antigo ou cancelado não conta.
    await db.execute(update(Produto).values(destaque=False))
    antigo = datetime.now(UTC) - timedelta(days=40)
    um = await db.scalar(select(Pedido.id).order_by(Pedido.criado_em).limit(1))
    await db.execute(update(Pedido).where(Pedido.id == um).values(criado_em=antigo))
    await db.commit()
    await client.put("/api/admin/config", json={**cfg, "mostrar_mais_pedidos": True}, headers=h)
    assert await _mais(client, mesa) == []


async def test_nota_interna_nunca_vai_para_o_cliente(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client)
    outra = await criar_ponto(db, loja, "Mesa 02")
    a = (await pedir(client, mesa, (burger, "1")))["sessao"]["id"]
    b = (await pedir(client, outra, (burger, "1")))["sessao"]["id"]
    for sid, nota in ((a, " aniversário  às 20h "), (b, "alergia a camarão")):
        r = await client.patch(
            f"/api/atendente/sessoes/{sid}", json={"nota_interna": nota}, headers=h
        )
        assert r.status_code == 200, r.text
    assert (await conta(client, h, a))["nota_interna"] == "aniversário às 20h"
    # Mudar só as pessoas não apaga o recado.
    r = await client.patch(f"/api/atendente/sessoes/{a}", json={"pessoas": 3}, headers=h)
    assert r.json()["nota_interna"] == "aniversário às 20h"
    for rota in ("", "/sessao"):
        assert "anivers" not in (await client.get(f"/api/publico/{mesa.qr_token}{rota}")).text

    r = await client.post(
        "/api/atendente/sessoes/juntar", json={"destino_id": a, "origens": [b]}, headers=h
    )
    assert r.json()["nota_interna"] == "aniversário às 20h / alergia a camarão"

    velha = datetime.now(UTC) - timedelta(days=DIAS_RETENCAO_NOME + 1)
    await db.execute(update(Sessao).values(status="fechada", fechada_em=velha))
    await expirar_sessoes_inativas(db, loja, datetime.now(UTC))
    await db.commit()
    assert set(await db.scalars(select(Sessao.nota_interna))) == {None}


async def test_aviso_de_sangria(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, burger, _, mesa = await cenario(
        db, client, taxa_servico_pct="0", limite_gaveta="110.00"
    )
    assert (await abrir_turno(client, h))["sangria_sugerida"] is None
    sid = (await pedir(client, mesa, (burger, "1")))["sessao"]["id"]
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos",
        json={"metodo": "dinheiro", "valor": "20.00", "recebido": "20.00"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    t = (await client.get("/api/caixa/turnos/atual", headers=h)).json()
    assert Decimal(t["sangria_sugerida"]) == Decimal("20.00")
    r = await client.post(
        "/api/caixa/movimentos",
        json={"tipo": "sangria", "valor": "20.00", "motivo": "cofre"},
        headers=h,
    )
    assert r.json()["sangria_sugerida"] is None


async def test_ultimo_pedido_da_mesa(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client)
    await pedir(client, mesa, (burger, "1"))
    p = await pedir(client, mesa, (burger, "1"))

    async def ultimo() -> datetime:
        m = (await client.get("/api/atendente/mesas", headers=h)).json()[0]
        return datetime.fromisoformat(m["sessoes"][0]["ultimo_pedido_em"])

    novo = await db.scalar(select(Pedido.criado_em).where(Pedido.id == p["pedido"]["id"]))
    assert await ultimo() == novo
    await db.execute(
        update(Pedido).where(Pedido.id == p["pedido"]["id"]).values(status="cancelado")
    )
    await db.commit()
    assert await ultimo() < novo
