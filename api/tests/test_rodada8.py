"""Passar itens de mesa, troco no pedido online, Wi-Fi, movimento por dia e hora
e recado para a equipe."""

import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ImpressaoFeita, Impressora, Pedido, Sessao
from app.services import relatorios
from tests.fabrica import criar_ponto, criar_usuario, logar
from tests.test_online import ENTREGA, RETIRADA, _cenario
from tests.util_melhorias import abrir_turno, cenario, conta, pedir

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agente"))


async def _mover(client: AsyncClient, h: dict, sid: str, ponto, *itens: dict):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/atendente/sessoes/{sid}/mover-itens",
        json={"ponto_id": str(ponto.id), "itens": [i["id"] for i in itens]},
        headers=h,
    )


# --- Passar itens -------------------------------------------------------------------------


async def test_mover_parte_do_pedido_abre_conta_na_mesa_livre(
    client: AsyncClient, db: AsyncSession
) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client, "atendente")
    outra = await criar_ponto(db, loja, "Mesa 02")
    imp = Impressora(loja_id=loja.id, nome="Cozinha", token_hash="x" * 64)
    db.add(imp)
    await db.commit()
    p = await pedir(client, mesa, (burger, "2"), (refri, "1"))
    sid, pid = p["sessao"]["id"], p["pedido"]["id"]
    db.add(ImpressaoFeita(loja_id=loja.id, impressora_id=imp.id, pedido_id=pid))
    await db.commit()

    r = await _mover(client, h, sid, outra, p["pedido"]["itens"][0])
    assert r.status_code == 200, r.text
    origem = r.json()
    assert Decimal(origem["subtotal"]) == Decimal("6.50")
    assert [i["nome"] for x in origem["pedidos"] for i in x["itens"]] == ["Refri"]
    assert Decimal(origem["pedidos"][0]["total"]) == Decimal("6.50")

    nova = await db.scalar(select(Sessao).where(Sessao.ponto_id == outra.id))
    assert nova.status == "aberta" and nova.subtotal == Decimal("40.00")
    novo = await db.scalar(select(Pedido).where(Pedido.sessao_id == nova.id))
    antigo = await db.scalar(select(Pedido).where(Pedido.id == pid))
    assert novo.numero != antigo.numero
    assert (novo.status, novo.criado_em) == (antigo.status, antigo.criado_em)
    # Já saiu na cozinha: não imprime de novo.
    feitas = await db.scalars(select(ImpressaoFeita.pedido_id))
    assert set(feitas) == {antigo.id, novo.id}


async def test_mover_pedido_inteiro_mantem_o_numero_e_entra_no_historico(
    client: AsyncClient, db: AsyncSession
) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client)
    outra = await criar_ponto(db, loja, "Mesa 02")
    a = await pedir(client, mesa, (burger, "1"), (refri, "1"))
    b = await pedir(client, outra, (refri, "1"))
    r = await _mover(client, h, a["sessao"]["id"], outra, *a["pedido"]["itens"])
    assert r.json()["pedidos"] == [] and Decimal(r.json()["total"]) == 0
    destino = (await client.get(f"/api/atendente/sessoes/{b['sessao']['id']}", headers=h)).json()
    assert Decimal(destino["subtotal"]) == Decimal("33.00")
    assert {x["numero"] for x in destino["pedidos"]} == {
        a["pedido"]["numero"],
        b["pedido"]["numero"],
    }
    linhas = (await client.get("/api/admin/historico?grupo=importantes", headers=h)).text
    assert "Item passado para outra mesa" in linhas
    assert "1× Burger, 1× Refri" in linhas and "para Mesa 02" in linhas


async def test_mover_recusas(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client)
    outra = await criar_ponto(db, loja, "Mesa 02")
    balcao = await criar_ponto(db, loja, "Balcão", tipo="balcao")
    p = await pedir(client, mesa, (burger, "1"), (refri, "1"))
    sid, (i1, i2) = p["sessao"]["id"], p["pedido"]["itens"]

    assert (await _mover(client, h, sid, mesa, i1)).json()["erro"] == "mesmo_ponto"
    assert (await _mover(client, h, sid, balcao, i1)).json()["erro"] == "destino_invalido"
    q = await pedir(client, outra, (refri, "1"))
    r = await _mover(client, h, sid, outra, q["pedido"]["itens"][0])
    assert r.status_code == 404
    await client.post(
        f"/api/atendente/itens/{i2['id']}/cancelar", json={"motivo": "errado"}, headers=h
    )
    assert (await _mover(client, h, sid, outra, i2)).json()["erro"] == "item_ja_cancelado"

    # Já pago: não pode sobrar conta menor que o recebido.
    await abrir_turno(client, h)
    c = await conta(client, h, sid)
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos",
        json={"metodo": "credito", "valor": "5.00"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert (await _mover(client, h, sid, outra, i1)).json()["erro"] == "pago_maior_que_total"
    assert (await conta(client, h, sid))["total"] == c["total"]


async def test_mover_espera_confirmacao_e_isola_lojas(
    client: AsyncClient, db: AsyncSession
) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(
        db, client, exigir_confirmacao_primeiro_pedido=True
    )
    outra = await criar_ponto(db, loja, "Mesa 02")
    p = await pedir(client, mesa, (burger, "1"))
    sid, item = p["sessao"]["id"], p["pedido"]["itens"][0]
    assert (await _mover(client, h, sid, outra, item)).json()["erro"] == "pedido_aguardando"

    _, h2, _, _, _, _, mesa2 = await cenario(db, client)
    assert (await _mover(client, h2, sid, mesa2, item)).status_code == 404
    assert (await _mover(client, h, sid, mesa2, item)).status_code == 404


async def test_mover_fecha_a_conta_que_ficou_paga(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client, taxa_servico_pct="0")
    outra = await criar_ponto(db, loja, "Mesa 02")
    await abrir_turno(client, h)
    p = await pedir(client, mesa, (burger, "1"), (refri, "1"))
    sid = p["sessao"]["id"]
    await client.patch(
        f"/api/painel/pedidos/{p['pedido']['id']}", json={"status": "entregue"}, headers=h
    )
    await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos",
        json={"metodo": "credito", "valor": "6.50"},
        headers=h,
    )
    r = await _mover(client, h, sid, outra, p["pedido"]["itens"][0])
    assert r.status_code == 200 and r.json()["status"] == "fechada"


# --- Troco ---------------------------------------------------------------------------------


async def _online(client: AsyncClient, token: str, produto, entrega: dict):  # type: ignore[no-untyped-def]
    from tests.test_online import _pedir

    return await _pedir(client, token, produto, entrega)


async def test_troco_no_pedido_online(client: AsyncClient, db: AsyncSession) -> None:
    from rgcomanda_impressora import montar_ticket

    _, h, burger, token = await _cenario(client, db)
    # 20,00 + 8,50 de entrega.
    pouco = {**ENTREGA, "pagar_com": "dinheiro", "troco_para": "28.00"}
    r = await _online(client, token, burger, pouco)
    assert r.status_code == 422 and r.json()["erro"] == "troco_insuficiente"
    assert "R$ 28,50" in r.json()["mensagem"]
    assert await db.scalar(select(Pedido.id)) is None  # nada ficou gravado

    r = await _online(client, token, burger, {**pouco, "troco_para": "50.00"})
    assert r.status_code == 201, r.text
    entrega = r.json()["sessao"]["entrega"]
    assert (entrega["pagar_com"], entrega["troco_para"]) == ("dinheiro", "50.00")
    painel = (await client.get("/api/caixa/entregas", headers=h)).json()
    assert painel["sem_entregador"][0]["troco"] == "21.50"

    ticket = montar_ticket(
        {"itens": [], "ponto": "Pedido online", "numero": 1, "hora": "10:00", "entrega": entrega}
    )
    assert b"troco para R$ 50,00" in ticket

    # Cartão não leva troco.
    r = await _online(client, token, burger, {**pouco, "pagar_com": "cartao"})
    assert "troco_para" not in r.json()["sessao"]["entrega"]


async def test_troco_ignorado_quando_paga_ao_pedir(client: AsyncClient, db: AsyncSession) -> None:
    _, _, burger, token = await _cenario(client, db, pagamento="pix")
    r = await _online(
        client, token, burger, {**RETIRADA, "pagar_com": "dinheiro", "troco_para": "1.00"}
    )
    assert r.status_code == 201, r.text
    assert "pagar_com" not in r.json()["sessao"]["entrega"]


# --- Wi-Fi ---------------------------------------------------------------------------------


async def test_wifi_so_no_qr_da_loja(client: AsyncClient, db: AsyncSession) -> None:
    loja, _, _, token = await _cenario(client, db)
    mesa = await criar_ponto(db, loja, "Mesa 01")
    assert "wifi" not in (await client.get(f"/api/publico/{mesa.qr_token}")).json()["loja"]
    loja.config = {**loja.config, "wifi_nome": "Padaria", "wifi_senha": "paozinho"}
    await db.commit()
    info = (await client.get(f"/api/publico/{mesa.qr_token}")).json()
    assert info["loja"]["wifi"] == {"nome": "Padaria", "senha": "paozinho"}
    r = await client.get(f"/api/publico/{token}")
    assert "paozinho" not in r.text


# --- Movimento -------------------------------------------------------------------------------


async def test_movimento_por_dia_e_hora(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client)
    # Segunda, 07/12/2026, 12h em São Paulo; e a segunda seguinte.
    for quando in (datetime(2026, 12, 7, 15, 10, tzinfo=UTC),) * 2 + (
        datetime(2026, 12, 14, 15, 50, tzinfo=UTC),
    ):
        p = await pedir(client, mesa, (burger, "1"))
        ped = await db.scalar(select(Pedido).where(Pedido.id == p["pedido"]["id"]))
        ped.criado_em = quando
    s = await db.scalar(select(Sessao))
    s.aberta_em = datetime(2026, 12, 7, 15, 0, tzinfo=UTC)
    s.fechada_em = s.aberta_em + timedelta(minutes=50)
    s.status = "fechada"
    await db.commit()

    r = await client.get("/api/admin/relatorios?de=2026-12-07&ate=2026-12-20", headers=h)
    corpo = r.json()
    assert corpo["movimento"] == [
        {
            "dia_semana": 1,
            "dia": "Segunda",
            "hora": 12,
            "pedidos": 3,
            "media": "1.5",
            "total": "60.00",
        }
    ]
    assert corpo["resumo"]["tempo_medio_mesa_min"] == 50
    r = await client.get("/api/admin/relatorios/movimento.csv", headers=h)
    assert r.status_code == 200 and "media" in r.text
    vazio = relatorios.Periodo(date(2026, 1, 1), date(2026, 1, 2), loja.fuso)
    assert await relatorios.movimento(db, loja.id, vazio) == []


# --- Recado ----------------------------------------------------------------------------------


@pytest.mark.parametrize("perfil", ["cozinha", "atendente"])
async def test_recado_para_a_equipe(client: AsyncClient, db: AsyncSession, perfil: str) -> None:
    loja, h, u, *_ = await cenario(db, client)
    h2 = await logar(client, loja, await criar_usuario(db, loja, perfil))
    assert (await client.get("/api/painel/recado", headers=h2)).json() == {"recado": None}
    r = await client.put("/api/admin/recado", json={"texto": "x"}, headers=h2)
    assert r.status_code == 403

    r = await client.put("/api/admin/recado", json={"texto": " Sem salmão hoje "}, headers=h)
    assert r.status_code == 200, r.text
    lido = (await client.get("/api/painel/recado", headers=h2)).json()["recado"]
    assert lido["texto"] == "Sem salmão hoje" and lido["por"] == u.nome

    # Venceu ontem: some sozinho.
    await db.refresh(loja)
    loja.config = {**loja.config, "recado": {**loja.config["recado"], "ate": "2020-01-01"}}
    await db.commit()
    assert (await client.get("/api/painel/recado", headers=h2)).json() == {"recado": None}
    r = await client.put("/api/admin/recado", json={"texto": ""}, headers=h)
    assert r.json() == {"recado": None}
