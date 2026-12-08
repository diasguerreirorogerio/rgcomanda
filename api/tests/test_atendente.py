"""Fase 6: área do atendente. Regras 6.1 (sessão), 6.2 (confirmação e cancelamento
com motivo e perfil) e operações de salão (transferir e juntar mesas)."""

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chamado, Evento, Pedido, PedidoItem, Sessao
from app.services.eventos import assinatura, proxima
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_loja,
    criar_ponto,
    criar_produto,
    criar_usuario,
    logar,
)


async def _cenario(db: AsyncSession, client: AsyncClient, perfil: str = "atendente", **cfg):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    loja.config = {**loja.config, "taxa_servico_pct": "10", **cfg}
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    refri = await criar_produto(
        db, loja, cat, "Refri", preco=Decimal("6.00"), setor_preparo="nenhum"
    )
    m1 = await criar_ponto(db, loja, "Mesa 01")
    m2 = await criar_ponto(db, loja, "Mesa 02")
    balcao = await criar_ponto(db, loja, "Balcão", tipo="balcao")
    u = await criar_usuario(db, loja, perfil)
    h = await logar(client, loja, u)
    return loja, h, u, burger, refri, m1, m2, balcao


async def _proximos(ps, n: int = 1) -> list[dict]:  # type: ignore[no-untyped-def]
    """Espera até n mensagens do canal da loja (a inscrição chega antes)."""
    eventos: list[dict] = []
    for _ in range(40):
        ev = await proxima(ps, 0.1)
        if ev:
            eventos.append(ev)
            if len(eventos) == n:
                break
    return eventos


def _itens(*produtos, qtd: str = "1"):  # type: ignore[no-untyped-def]
    return {"itens": [{"produto_id": str(p.id), "quantidade": qtd} for p in produtos]}


async def _pedido_qr(client: AsyncClient, ponto, *produtos):  # type: ignore[no-untyped-def]
    r = await client.post(
        f"/api/publico/{ponto.qr_token}/pedidos", json=_itens(*produtos), headers=chave()
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _lancar(client: AsyncClient, h, ponto, *produtos, qtd: str = "1"):  # type: ignore[no-untyped-def]
    r = await client.post(
        f"/api/atendente/pontos/{ponto.id}/pedidos",
        json=_itens(*produtos, qtd=qtd),
        headers={**h, **chave()},
    )
    assert r.status_code == 201, r.text
    return r.json()


# --- Lançar pedido ---------------------------------------------------------------------


async def test_atendente_lanca_pedido_na_mesa(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, u, burger, refri, m1, *_ = await _cenario(
        db, client, exigir_confirmacao_primeiro_pedido=True
    )
    corpo = await _lancar(client, h, m1, burger, qtd="2")
    assert corpo["pedido"]["origem"] == "atendente"
    # Pedido do atendente não passa pela confirmação.
    assert corpo["pedido"]["status"] == "recebido"
    assert corpo["sessao"]["subtotal"] == "40.00"
    assert corpo["sessao"]["taxa_servico"] == "4.00"
    pedido = await db.get(Pedido, corpo["pedido"]["id"])
    assert pedido.criado_por == u.id

    # Segundo lançamento cai na mesma conta.
    corpo2 = await _lancar(client, h, m1, refri)
    assert corpo2["sessao"]["id"] == corpo["sessao"]["id"]
    assert corpo2["pedido"]["status"] == "pronto"


async def test_lancar_exige_idempotency_key_e_nao_duplica(
    client: AsyncClient, db: AsyncSession
) -> None:
    _, h, _, burger, _, m1, *_ = await _cenario(db, client)
    url = f"/api/atendente/pontos/{m1.id}/pedidos"
    r = await client.post(url, json=_itens(burger), headers=h)
    assert r.status_code == 400
    k = chave()
    r1 = await client.post(url, json=_itens(burger), headers={**h, **k})
    r2 = await client.post(url, json=_itens(burger), headers={**h, **k})
    assert (r1.status_code, r2.status_code) == (201, 200)
    assert r1.json()["pedido"]["id"] == r2.json()["pedido"]["id"]


async def test_lancar_em_sessao_de_balcao(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, refri, _, _, balcao = await _cenario(db, client)
    primeiro = await _lancar(client, h, balcao, burger)
    outro = await _lancar(client, h, balcao, burger)
    # Balcão: cada lançamento pelo ponto abre um pedido novo.
    assert primeiro["sessao"]["id"] != outro["sessao"]["id"]
    sid = primeiro["sessao"]["id"]
    r = await client.post(
        f"/api/atendente/sessoes/{sid}/pedidos", json=_itens(refri), headers={**h, **chave()}
    )
    assert r.status_code == 201, r.text
    assert r.json()["sessao"]["id"] == sid
    assert r.json()["sessao"]["total"] == "26.00"  # sem taxa no balcão


async def test_cozinha_nao_acessa_area_do_atendente(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, m1, *_ = await _cenario(db, client, perfil="cozinha")
    r = await client.post(
        f"/api/atendente/pontos/{m1.id}/pedidos", json=_itens(burger), headers={**h, **chave()}
    )
    assert r.status_code == 403
    assert (await client.get("/api/atendente/mesas", headers=h)).status_code == 403


# --- Mesas ------------------------------------------------------------------------------


async def test_mapa_de_mesas(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, m1, m2, balcao = await _cenario(
        db, client, exigir_confirmacao_primeiro_pedido=True
    )
    await _pedido_qr(client, m1, burger)
    await _pedido_qr(client, m2, burger)
    await client.post(f"/api/publico/{m2.qr_token}/chamados", json={"tipo": "garcom"})
    await _lancar(client, h, balcao, burger)
    await _lancar(client, h, balcao, burger)

    r = await client.get("/api/atendente/mesas", headers=h)
    assert r.status_code == 200
    mesas = {m["identificador"]: m for m in r.json()}
    assert mesas["Mesa 01"]["situacao"] == "ocupada"
    s1 = mesas["Mesa 01"]["sessoes"][0]
    assert s1["aguardando"] == 1
    assert s1["total"] == "22.00"
    assert mesas["Mesa 02"]["situacao"] == "chamado"
    assert mesas["Mesa 02"]["sessoes"][0]["chamados"] == ["garcom"]
    assert len(mesas["Balcão"]["sessoes"]) == 2


async def test_mesa_com_conta_pedida(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, m1, m2, _ = await _cenario(db, client)
    await _pedido_qr(client, m1, burger)
    r = await client.post(f"/api/publico/{m1.qr_token}/chamados", json={"tipo": "conta"})
    assert r.status_code in (200, 201), r.text
    mesas = {
        m["identificador"]: m for m in (await client.get("/api/atendente/mesas", headers=h)).json()
    }
    assert mesas["Mesa 01"]["situacao"] == "conta"
    assert mesas["Mesa 02"]["situacao"] == "livre"
    assert mesas["Mesa 02"]["sessoes"] == []


async def test_atualizar_pessoas_e_nome(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, m1, *_ = await _cenario(db, client)
    sid = (await _lancar(client, h, m1, burger))["sessao"]["id"]
    r = await client.patch(
        f"/api/atendente/sessoes/{sid}", json={"pessoas": 4, "nome_cliente": "  Ana "}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json()["pessoas"] == 4
    assert r.json()["nome_cliente"] == "Ana"
    assert r.json()["ponto"]["identificador"] == "Mesa 01"
    r = await client.patch(f"/api/atendente/sessoes/{sid}", json={"pessoas": 0}, headers=h)
    assert r.status_code == 422


# --- Confirmar ----------------------------------------------------------------------------


async def test_confirmar_primeiro_pedido(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, u, burger, refri, m1, *_ = await _cenario(
        db, client, exigir_confirmacao_primeiro_pedido=True
    )
    p = (await _pedido_qr(client, m1, burger))["pedido"]
    assert p["status"] == "aguardando_confirmacao"
    async with assinatura(loja.id) as ps:
        r = await client.post(f"/api/atendente/pedidos/{p['id']}/confirmar", headers=h)
        assert r.status_code == 200, r.text
        (ev,) = await _proximos(ps)
    assert ev["tipo"] == "pedido.atualizado"
    assert ev["status"] == "recebido"
    pedido = await db.get(Pedido, p["id"])
    await db.refresh(pedido)
    assert pedido.status == "recebido"
    assert pedido.confirmado_em is not None
    evento = await db.scalar(select(Evento).where(Evento.tipo == "pedido.confirmado"))
    assert evento.usuario_id == u.id

    # Confirmar de novo é erro; os próximos pedidos da mesa já vão direto.
    r = await client.post(f"/api/atendente/pedidos/{p['id']}/confirmar", headers=h)
    assert r.status_code == 409
    assert r.json()["erro"] == "pedido_ja_confirmado"
    p2 = (await _pedido_qr(client, m1, refri))["pedido"]
    assert p2["status"] == "pronto"


async def test_confirmar_pedido_so_de_bebida_vai_para_pronto(
    client: AsyncClient, db: AsyncSession
) -> None:
    _, h, _, _, refri, m1, *_ = await _cenario(db, client, exigir_confirmacao_primeiro_pedido=True)
    p = (await _pedido_qr(client, m1, refri))["pedido"]
    r = await client.post(f"/api/atendente/pedidos/{p['id']}/confirmar", headers=h)
    status = next(x for x in r.json()["pedidos"] if x["id"] == p["id"])["status"]
    assert status == "pronto"


# --- Cancelar --------------------------------------------------------------------------------


async def test_cancelar_item_exige_motivo(client: AsyncClient, db: AsyncSession) -> None:
    _, h, u, burger, refri, m1, *_ = await _cenario(db, client)
    corpo = await _lancar(client, h, m1, burger, refri)
    itens = corpo["pedido"]["itens"]
    item_burger = next(i for i in itens if i["nome"] == "Burger")

    url = f"/api/atendente/itens/{item_burger['id']}/cancelar"
    assert (await client.post(url, json={}, headers=h)).status_code == 422
    assert (await client.post(url, json={"motivo": "  "}, headers=h)).status_code == 422

    r = await client.post(url, json={"motivo": "Cliente desistiu"}, headers=h)
    assert r.status_code == 200, r.text
    sessao = r.json()
    assert sessao["subtotal"] == "6.00"
    assert sessao["taxa_servico"] == "0.60"
    assert sessao["total"] == "6.60"
    pedido = sessao["pedidos"][0]
    assert pedido["total"] == "6.00"
    assert pedido["status"] != "cancelado"
    cancelado = next(i for i in pedido["itens"] if i["id"] == item_burger["id"])
    assert cancelado["status"] == "cancelado"
    assert cancelado["motivo_cancelamento"] == "Cliente desistiu"

    item = await db.get(PedidoItem, item_burger["id"])
    assert item.cancelado_por == u.id
    ev = await db.scalar(select(Evento).where(Evento.tipo == "item.cancelado"))
    assert ev.dados["motivo"] == "Cliente desistiu"
    assert ev.usuario_id == u.id

    r = await client.post(url, json={"motivo": "De novo"}, headers=h)
    assert r.status_code == 409
    assert r.json()["erro"] == "item_ja_cancelado"


async def test_cancelar_ultimo_item_cancela_pedido(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, m1, *_ = await _cenario(db, client)
    corpo = await _lancar(client, h, m1, burger)
    item_id = corpo["pedido"]["itens"][0]["id"]
    r = await client.post(
        f"/api/atendente/itens/{item_id}/cancelar", json={"motivo": "Errado"}, headers=h
    )
    assert r.json()["pedidos"][0]["status"] == "cancelado"
    assert r.json()["total"] == "0.00"


async def test_recusar_pedido_do_qr(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, _, m1, *_ = await _cenario(
        db, client, exigir_confirmacao_primeiro_pedido=True
    )
    p = (await _pedido_qr(client, m1, burger, burger))["pedido"]
    async with assinatura(loja.id) as ps:
        r = await client.post(
            f"/api/atendente/pedidos/{p['id']}/cancelar",
            json={"motivo": "Ninguém na mesa"},
            headers=h,
        )
        (ev,) = await _proximos(ps)
    assert r.status_code == 200, r.text
    assert ev["status"] == "cancelado"
    assert r.json()["total"] == "0.00"
    assert all(i["status"] == "cancelado" for i in r.json()["pedidos"][0]["itens"])
    evento = await db.scalar(select(Evento).where(Evento.tipo == "pedido.cancelado"))
    assert evento.dados["status_anterior"] == "aguardando_confirmacao"
    assert evento.dados["itens"] == 2
    r = await client.post(
        f"/api/atendente/pedidos/{p['id']}/cancelar", json={"motivo": "outra"}, headers=h
    )
    assert r.json()["erro"] == "pedido_ja_cancelado"


async def test_nao_cancela_em_sessao_fechada(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, m1, *_ = await _cenario(db, client)
    corpo = await _lancar(client, h, m1, burger)
    sessao = await db.get(Sessao, corpo["sessao"]["id"])
    sessao.status = "fechada"
    await db.commit()
    r = await client.post(
        f"/api/atendente/itens/{corpo['pedido']['itens'][0]['id']}/cancelar",
        json={"motivo": "Tarde demais"},
        headers=h,
    )
    assert r.status_code == 409
    assert r.json()["erro"] == "sessao_encerrada"


# --- Transferir ---------------------------------------------------------------------------------


async def test_transferir_mesa(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, _, m1, m2, _ = await _cenario(db, client)
    corpo = await _lancar(client, h, m1, burger)
    sid = corpo["sessao"]["id"]
    await client.post(f"/api/publico/{m1.qr_token}/chamados", json={"tipo": "garcom"})

    async with assinatura(loja.id) as ps:
        r = await client.post(
            f"/api/atendente/sessoes/{sid}/transferir", json={"ponto_id": str(m2.id)}, headers=h
        )
        eventos = await _proximos(ps, 2)
    assert r.status_code == 200, r.text
    assert r.json()["ponto"]["identificador"] == "Mesa 02"
    assert r.json()["chamados"] == ["garcom"]  # o chamado vai junto
    assert {e["ponto_id"] for e in eventos} == {str(m1.id), str(m2.id)}
    assert all(e["tipo"] == "sessao.atualizada" for e in eventos)

    # A Mesa 01 ficou livre: o QR dela não vê mais a conta.
    r = await client.get(f"/api/publico/{m1.qr_token}/sessao")
    assert r.status_code == 404
    r = await client.get(f"/api/publico/{m2.qr_token}/sessao")
    assert r.json()["id"] == sid
    ev = await db.scalar(select(Evento).where(Evento.tipo == "sessao.transferida"))
    assert ev.dados["para_identificador"] == "Mesa 02"


async def test_transferir_para_mesa_ocupada_falha(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, m1, m2, _ = await _cenario(db, client)
    sid = (await _lancar(client, h, m1, burger))["sessao"]["id"]
    await _lancar(client, h, m2, burger)
    url = f"/api/atendente/sessoes/{sid}/transferir"
    r = await client.post(url, json={"ponto_id": str(m2.id)}, headers=h)
    assert r.status_code == 409
    assert r.json()["erro"] == "mesa_ocupada"
    r = await client.post(url, json={"ponto_id": str(m1.id)}, headers=h)
    assert r.json()["erro"] == "mesmo_ponto"


async def test_transferir_balcao_para_mesa_aplica_taxa(
    client: AsyncClient, db: AsyncSession
) -> None:
    _, h, _, burger, _, m1, _, balcao = await _cenario(db, client)
    corpo = await _lancar(client, h, balcao, burger)
    assert corpo["sessao"]["taxa_servico"] == "0.00"
    r = await client.post(
        f"/api/atendente/sessoes/{corpo['sessao']['id']}/transferir",
        json={"ponto_id": str(m1.id)},
        headers=h,
    )
    assert r.json()["taxa_servico"] == "2.00"
    assert r.json()["total"] == "22.00"


# --- Juntar -----------------------------------------------------------------------------------


async def test_juntar_mesas(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, refri, m1, m2, _ = await _cenario(db, client)
    m3 = await criar_ponto(db, loja, "Mesa 03")
    s1 = (await _lancar(client, h, m1, burger))["sessao"]["id"]
    s2 = (await _lancar(client, h, m2, refri))["sessao"]["id"]
    s3 = (await _lancar(client, h, m3, burger))["sessao"]["id"]
    await client.patch(f"/api/atendente/sessoes/{s1}", json={"pessoas": 2}, headers=h)
    await client.patch(
        f"/api/atendente/sessoes/{s2}", json={"pessoas": 3, "nome_cliente": "Bia"}, headers=h
    )
    await client.post(f"/api/publico/{m2.qr_token}/chamados", json={"tipo": "conta"})

    r = await client.post(
        "/api/atendente/sessoes/juntar",
        json={"destino_id": s1, "origens": [s2, s3]},
        headers=h,
    )
    assert r.status_code == 200, r.text
    destino = r.json()
    assert len(destino["pedidos"]) == 3
    assert destino["subtotal"] == "46.00"
    assert destino["total"] == "50.60"
    assert destino["pessoas"] == 5
    assert destino["nome_cliente"] == "Bia"
    # O pedido de conta da Mesa 02 acompanha a junção.
    assert destino["status"] == "conta_solicitada"
    assert destino["chamados"] == ["conta"]

    for sid in (s2, s3):
        o = await db.get(Sessao, sid)
        await db.refresh(o)
        assert o.status == "cancelada"
        assert o.total == Decimal("0.00")
    assert (
        await db.scalar(select(Chamado.sessao_id).where(Chamado.tipo == "conta"))
        == (await db.get(Sessao, s1)).id
    )
    mesas = {
        m["identificador"]: m for m in (await client.get("/api/atendente/mesas", headers=h)).json()
    }
    assert mesas["Mesa 02"]["situacao"] == "livre"
    assert mesas["Mesa 03"]["situacao"] == "livre"
    ev = await db.scalar(select(Evento).where(Evento.tipo == "sessao.juntada"))
    assert set(ev.dados["origens"]) == {s2, s3}


async def test_juntar_valida_entrada(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, m1, *_ = await _cenario(db, client)
    s1 = (await _lancar(client, h, m1, burger))["sessao"]["id"]
    r = await client.post(
        "/api/atendente/sessoes/juntar", json={"destino_id": s1, "origens": [s1]}, headers=h
    )
    assert r.json()["erro"] == "mesma_sessao"
    r = await client.post(
        "/api/atendente/sessoes/juntar", json={"destino_id": s1, "origens": []}, headers=h
    )
    assert r.status_code == 422


# --- Isolamento ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "metodo,caminho,corpo",
    [
        ("get", "/api/atendente/sessoes/{sessao}", None),
        ("post", "/api/atendente/sessoes/{sessao}/pedidos", "itens"),
        ("post", "/api/atendente/pontos/{ponto}/pedidos", "itens"),
        ("post", "/api/atendente/pedidos/{pedido}/confirmar", None),
        ("post", "/api/atendente/pedidos/{pedido}/cancelar", {"motivo": "invasão"}),
        ("post", "/api/atendente/itens/{item}/cancelar", {"motivo": "invasão"}),
        ("post", "/api/atendente/sessoes/{sessao}/transferir", "ponto"),
    ],
)
async def test_outra_loja_nao_mexe(  # type: ignore[no-untyped-def]
    client: AsyncClient, db: AsyncSession, metodo, caminho, corpo
) -> None:
    _, h, _, burger, _, m1, m2, _ = await _cenario(
        db, client, exigir_confirmacao_primeiro_pedido=True
    )
    alvo = await _pedido_qr(client, m1, burger)
    _, h_outra, _, burger_outra, *_ = await _cenario(db, client)
    ids = {
        "sessao": alvo["sessao"]["id"],
        "pedido": alvo["pedido"]["id"],
        "item": alvo["pedido"]["itens"][0]["id"],
        "ponto": str(m1.id),
    }
    if corpo == "itens":
        corpo = _itens(burger_outra)
    elif corpo == "ponto":
        corpo = {"ponto_id": str(m2.id)}
    r = await client.request(
        metodo.upper(), caminho.format(**ids), json=corpo, headers={**h_outra, **chave()}
    )
    assert r.status_code == 404, r.text
    pedido = await db.get(Pedido, alvo["pedido"]["id"])
    await db.refresh(pedido)
    assert pedido.status == "aguardando_confirmacao"


async def test_pedidos_pendentes_do_salao(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, refri, m1, m2, _ = await _cenario(
        db, client, exigir_confirmacao_primeiro_pedido=True
    )
    aguardando = (await _pedido_qr(client, m1, burger))["pedido"]
    pronto = (await _lancar(client, h, m2, refri))["pedido"]  # só bebida: já nasce pronto
    await _lancar(client, h, m2, burger)  # recebido: não aparece
    r = await client.get("/api/atendente/pedidos", headers=h)
    assert r.status_code == 200
    por_id = {p["id"]: p for p in r.json()}
    assert set(por_id) == {aguardando["id"], pronto["id"]}
    assert por_id[aguardando["id"]]["ponto"]["identificador"] == "Mesa 01"
    assert por_id[pronto["id"]]["itens"][0]["nome"] == "Refri"
    assert por_id[pronto["id"]]["pronto_em"] is not None
