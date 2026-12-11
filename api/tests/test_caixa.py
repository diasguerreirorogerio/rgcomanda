"""Regra 6.3: conta e caixa. Turno, sangria/suprimento, pagamentos mistos e
parciais, troco, divisão, taxa de serviço, desconto (gerente) e fechamento."""

from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chamado, Evento, Pagamento, Sessao
from app.services.caixa import dividir_igual
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_loja,
    criar_ponto,
    criar_produto,
    criar_usuario,
    logar,
)


async def _cenario(db: AsyncSession, client: AsyncClient, perfil: str = "caixa"):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    loja.config = {**loja.config, "taxa_servico_pct": "10"}
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    refri = await criar_produto(
        db, loja, cat, "Refri", preco=Decimal("6.50"), setor_preparo="nenhum"
    )
    mesa = await criar_ponto(db, loja, "Mesa 01")
    balcao = await criar_ponto(db, loja, "Balcão", tipo="balcao")
    u = await criar_usuario(db, loja, perfil)
    h = await logar(client, loja, u)
    return loja, h, u, burger, refri, mesa, balcao


async def _pedido(client: AsyncClient, ponto, *itens):  # type: ignore[no-untyped-def]
    corpo = {"itens": [{"produto_id": str(p.id), "quantidade": q} for p, q in itens]}
    r = await client.post(f"/api/publico/{ponto.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    return r.json()


async def _abrir(client: AsyncClient, h, valor: str = "100.00"):  # type: ignore[no-untyped-def]
    r = await client.post("/api/caixa/turnos", json={"valor_abertura": valor}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


async def _pagar(client: AsyncClient, h, sid: str, metodo: str, valor: str, **extra):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/caixa/sessoes/{sid}/pagamentos",
        json={"metodo": metodo, "valor": valor, **extra},
        headers=h,
    )


# --- Turno ---------------------------------------------


async def test_abrir_turno_unico(client: AsyncClient, db: AsyncSession) -> None:
    _, h, u, *_ = await _cenario(db, client)
    assert (await client.get("/api/caixa/turnos/atual", headers=h)).json() is None
    t = await _abrir(client, h, "150.00")
    assert t["status"] == "aberto"
    assert t["aberto_por"] == u.nome
    assert t["resumo"]["dinheiro_esperado"] == "150.00"
    r = await client.post("/api/caixa/turnos", json={"valor_abertura": "10.00"}, headers=h)
    assert r.status_code == 409
    assert r.json()["erro"] == "turno_ja_aberto"
    assert (await client.get("/api/caixa/turnos/atual", headers=h)).json()["id"] == t["id"]


async def test_um_caixa_por_operador(client: AsyncClient, db: AsyncSession) -> None:
    loja, h1, _, burger, _, mesa, _ = await _cenario(db, client)
    h2 = await logar(client, loja, await criar_usuario(db, loja, "caixa"))
    t1 = await _abrir(client, h1, "100.00")
    t2 = await _abrir(client, h2, "80.00")
    assert t1["id"] != t2["id"]
    abertos = (await client.get("/api/caixa/turnos/abertos", headers=h1)).json()
    assert {t["id"] for t in abertos} == {t1["id"], t2["id"]}
    # Cada pagamento cai na gaveta de quem registrou.
    sid = (await _pedido(client, mesa, (burger, "2")))["sessao"]["id"]  # 44.00
    assert (await _pagar(client, h1, sid, "dinheiro", "20.00")).status_code == 201
    assert (await _pagar(client, h2, sid, "dinheiro", "24.00")).status_code == 201
    r1 = (await client.get("/api/caixa/turnos/atual", headers=h1)).json()["resumo"]
    r2 = (await client.get("/api/caixa/turnos/atual", headers=h2)).json()["resumo"]
    assert (r1["dinheiro_esperado"], r2["dinheiro_esperado"]) == ("120.00", "104.00")
    # Um operador não fecha o caixa do outro; o gerente fecha.
    r = await client.post(
        f"/api/caixa/turnos/{t1['id']}/fechar", json={"valor_contado": "120.00"}, headers=h2
    )
    assert r.status_code == 403 and r.json()["erro"] == "turno_de_outro_operador"
    hg = await logar(client, loja, await criar_usuario(db, loja, "gerente"))
    r = await client.post(
        f"/api/caixa/turnos/{t1['id']}/fechar", json={"valor_contado": "120.00"}, headers=hg
    )
    assert r.status_code == 200 and r.json()["diferenca"] == "0.00"
    assert (await client.get("/api/caixa/turnos/atual", headers=h2)).json()["id"] == t2["id"]


async def test_pagamento_exige_turno(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, mesa, _ = await _cenario(db, client)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    r = await _pagar(client, h, sid, "credito", "22.00")
    assert r.status_code == 409
    assert r.json()["erro"] == "turno_fechado"


async def test_sangria_e_suprimento(client: AsyncClient, db: AsyncSession) -> None:
    _, h, *_ = await _cenario(db, client)
    await _abrir(client, h, "50.00")
    r = await client.post(
        "/api/caixa/movimentos",
        json={"tipo": "suprimento", "valor": "30.00", "motivo": "Troco extra"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/caixa/movimentos",
        json={"tipo": "sangria", "valor": "90.00", "motivo": "Depósito"},
        headers=h,
    )
    assert r.status_code == 409
    assert r.json()["erro"] == "sangria_maior_que_saldo"
    r = await client.post(
        "/api/caixa/movimentos",
        json={"tipo": "sangria", "valor": "60.00", "motivo": "Depósito"},
        headers=h,
    )
    resumo = r.json()["resumo"]
    assert resumo["suprimentos"] == "30.00"
    assert resumo["sangrias"] == "60.00"
    assert resumo["dinheiro_esperado"] == "20.00"
    assert len(r.json()["movimentos"]) == 2
    r = await client.post(
        "/api/caixa/movimentos", json={"tipo": "sangria", "valor": "1.00", "motivo": ""}, headers=h
    )
    assert r.status_code == 422


# --- Pagamentos e fechamento ---------------------------------------------


async def test_pagamento_misto_com_troco_e_fechamento(
    client: AsyncClient, db: AsyncSession
) -> None:
    _, h, u, burger, refri, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    sid = (await _pedido(client, mesa, (burger, "2"), (refri, "1")))["sessao"]["id"]
    conta = (await client.get(f"/api/caixa/sessoes/{sid}", headers=h)).json()
    assert conta["subtotal"] == "46.50"
    assert conta["taxa_servico"] == "4.65"
    assert conta["total"] == "51.15"
    assert conta["pendente"] == "51.15"

    # Fechar antes de pagar: recusado.
    r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
    assert r.status_code == 409
    assert r.json()["erro"] == "conta_pendente"

    r = await _pagar(client, h, sid, "credito", "30.00")
    assert r.status_code == 201, r.text
    assert r.json()["conta"]["pendente"] == "21.15"

    # Mais que o pendente: recusado.
    r = await _pagar(client, h, sid, "debito", "30.00")
    assert r.status_code == 422
    assert r.json()["erro"] == "valor_maior_que_pendente"

    # Dinheiro com troco.
    r = await _pagar(client, h, sid, "dinheiro", "21.15", recebido="50.00")
    assert r.status_code == 201
    assert r.json()["troco"] == "28.85"
    conta = r.json()["conta"]
    assert conta["total_pago"] == "51.15"
    assert conta["pendente"] == "0.00"
    assert [p["metodo"] for p in conta["pagamentos"]] == ["credito", "dinheiro"]

    r = await _pagar(client, h, sid, "dinheiro", "1.00", recebido="0.50")
    assert r.status_code == 422  # nada mais pendente

    r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "fechada"
    assert r.json()["fechada_por"] == u.nome
    # A mesa ficou livre: o próximo QR abre conta nova.
    nova = (await _pedido(client, mesa, (refri, "1")))["sessao"]["id"]
    assert nova != sid
    r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
    assert r.json()["erro"] == "sessao_encerrada"


async def test_recebido_menor_que_valor(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    r = await _pagar(client, h, sid, "dinheiro", "22.00", recebido="20.00")
    assert r.json()["erro"] == "recebido_menor_que_valor"
    r = await _pagar(client, h, sid, "pix_online", "22.00")
    assert r.status_code == 422  # Pix do cliente não é registrado no balcão
    r = await _pagar(client, h, sid, "credito", 22.0)
    assert r.status_code == 422  # dinheiro nunca como float


async def test_fechar_com_pedido_aguardando_e_chamados(
    client: AsyncClient, db: AsyncSession
) -> None:
    loja, h, _, burger, refri, mesa, _ = await _cenario(db, client)
    loja.config = {**loja.config, "exigir_confirmacao_primeiro_pedido": True}
    await db.commit()
    await _abrir(client, h)
    corpo = await _pedido(client, mesa, (refri, "1"))
    sid = corpo["sessao"]["id"]
    r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
    assert r.json()["erro"] == "pedido_aguardando"
    # Atendente confirma; cliente pede a conta; caixa recebe e fecha.
    await client.post(f"/api/atendente/pedidos/{corpo['pedido']['id']}/confirmar", headers=h)
    await client.post(f"/api/publico/{mesa.qr_token}/chamados", json={"tipo": "conta"})
    await _pagar(client, h, sid, "pix_balcao", "7.15")
    r = await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)
    assert r.status_code == 200, r.text
    chamado = await db.scalar(select(Chamado).where(Chamado.sessao_id == r.json()["id"]))
    await db.refresh(chamado)
    assert chamado.status == "atendido"


async def test_conta_zerada_fecha_sem_pagamento(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    corpo = await _pedido(client, mesa, (burger, "1"))
    await client.post(
        f"/api/atendente/pedidos/{corpo['pedido']['id']}/cancelar",
        json={"motivo": "Desistiu"},
        headers=h,
    )
    r = await client.post(f"/api/caixa/sessoes/{corpo['sessao']['id']}/fechar", headers=h)
    assert r.status_code == 200, r.text


# --- Taxa e desconto ---------------------------------------------


async def test_cliente_recusa_taxa(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    r = await client.put(f"/api/caixa/sessoes/{sid}/taxa", json={"cobrar_taxa": False}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["taxa_servico"] == "0.00"
    assert r.json()["total"] == "20.00"
    assert r.json()["cobrar_taxa"] is False
    # Novo pedido continua sem taxa.
    await _pedido(client, mesa, (burger, "1"))
    conta = (await client.get(f"/api/caixa/sessoes/{sid}", headers=h)).json()
    assert conta["total"] == "40.00"
    r = await client.put(f"/api/caixa/sessoes/{sid}/taxa", json={"cobrar_taxa": True}, headers=h)
    assert r.json()["total"] == "44.00"
    ev = await db.scalar(select(Evento).where(Evento.tipo == "sessao.taxa"))
    assert ev is not None


async def test_recusar_taxa_depois_de_pago_exige_estorno(
    client: AsyncClient, db: AsyncSession
) -> None:
    _, h, _, burger, _, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    await _pagar(client, h, sid, "credito", "22.00")
    r = await client.put(f"/api/caixa/sessoes/{sid}/taxa", json={"cobrar_taxa": False}, headers=h)
    assert r.status_code == 409
    assert r.json()["erro"] == "pago_maior_que_total"
    sessao = await db.get(Sessao, sid)
    await db.refresh(sessao)
    assert sessao.cobrar_taxa is True


async def test_desconto_so_gerente(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, _, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    url = f"/api/caixa/sessoes/{sid}/desconto"
    r = await client.put(url, json={"valor": "5.00"}, headers=h)
    assert r.status_code == 403

    g = await criar_usuario(db, loja, "gerente")
    hg = await logar(client, loja, g)
    r = await client.put(url, json={"valor": "30.00"}, headers=hg)
    assert r.status_code == 422
    assert r.json()["erro"] == "desconto_maior_que_conta"
    r = await client.put(url, json={"valor": "5.00", "motivo": "Cliente fiel"}, headers=hg)
    assert r.status_code == 200, r.text
    assert r.json()["desconto"] == "5.00"
    assert r.json()["total"] == "17.00"
    ev = await db.scalar(select(Evento).where(Evento.tipo == "sessao.desconto"))
    assert ev.usuario_id == g.id
    assert ev.dados["motivo"] == "Cliente fiel"


# --- Estorno ---------------------------------------------


async def test_estorno_so_gerente_e_volta_pendente(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, _, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    pid = (await _pagar(client, h, sid, "debito", "22.00")).json()["pagamento_id"]
    url = f"/api/caixa/pagamentos/{pid}/estornar"
    assert (await client.post(url, json={"motivo": "Errado"}, headers=h)).status_code == 403

    hg = await logar(client, loja, await criar_usuario(db, loja, "gerente"))
    assert (await client.post(url, json={}, headers=hg)).status_code == 422
    r = await client.post(url, json={"motivo": "Lançado em débito, era crédito"}, headers=hg)
    assert r.status_code == 200, r.text
    assert r.json()["total_pago"] == "0.00"
    assert r.json()["pendente"] == "22.00"
    assert r.json()["pagamentos"][0]["status"] == "estornado"
    r = await client.post(url, json={"motivo": "De novo"}, headers=hg)
    assert r.json()["erro"] == "pagamento_nao_estornavel"


# --- Divisão ---------------------------------------------


def test_dividir_igual_distribui_centavos() -> None:
    partes = dividir_igual(Decimal("100.00"), 3)
    assert partes == [Decimal("33.34"), Decimal("33.33"), Decimal("33.33")]
    assert sum(partes) == Decimal("100.00")
    assert dividir_igual(Decimal("0.01"), 2) == [Decimal("0.01"), Decimal("0.00")]


async def test_divisao_por_pessoas(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    sid = (await _pedido(client, mesa, (burger, "5")))["sessao"]["id"]  # 110.00
    await _pagar(client, h, sid, "credito", "10.00")
    r = await client.get(f"/api/caixa/sessoes/{sid}/divisao?pessoas=3", headers=h)
    assert r.status_code == 200
    partes = r.json()["partes"]
    assert [p["valor"] for p in partes] == ["33.34", "33.33", "33.33"]
    assert partes[0]["descricao"] == "Parte 1 de 3"
    for p in partes:
        r = await _pagar(client, h, sid, "debito", p["valor"], descricao=p["descricao"])
        assert r.status_code == 201, r.text
    assert r.json()["conta"]["pendente"] == "0.00"
    assert (await client.post(f"/api/caixa/sessoes/{sid}/fechar", headers=h)).status_code == 200


async def test_divisao_por_itens(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, refri, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    corpo = await _pedido(client, mesa, (burger, "1"), (refri, "2"))
    sid = corpo["sessao"]["id"]
    item_refri = next(i for i in corpo["pedido"]["itens"] if i["nome"] == "Refri")
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/divisao/itens", json={"itens": [item_refri["id"]]}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json() == {
        "subtotal": "13.00",
        "taxa_servico": "1.30",
        "valor": "14.30",
        "descricao": "Itens: 2× Refri",
    }
    # Item de outra conta não entra.
    outro = await criar_ponto(db, loja, "Mesa 02")
    alheio = (await _pedido(client, outro, (burger, "1")))["pedido"]["itens"][0]["id"]
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/divisao/itens", json={"itens": [alheio]}, headers=h
    )
    assert r.json()["erro"] == "itens_invalidos"


# --- Fechamento de turno ---------------------------------------------


async def test_fechamento_do_turno_bate_por_metodo(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, refri, mesa, balcao = await _cenario(db, client)
    turno = await _abrir(client, h, "100.00")
    s1 = (await _pedido(client, mesa, (burger, "2")))["sessao"]["id"]  # 44.00
    await _pagar(client, h, s1, "dinheiro", "24.00", recebido="30.00")
    await _pagar(client, h, s1, "credito", "20.00")
    s2 = (await _pedido(client, balcao, (refri, "2")))["sessao"]["id"]  # 13.00, sem taxa
    await _pagar(client, h, s2, "pix_balcao", "13.00")
    await client.post(
        "/api/caixa/movimentos",
        json={"tipo": "sangria", "valor": "50.00", "motivo": "Cofre"},
        headers=h,
    )
    r = await client.post(
        f"/api/caixa/turnos/{turno['id']}/fechar", json={"valor_contado": "73.50"}, headers=h
    )
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["status"] == "fechado"
    resumo = t["resumo"]
    por = {m["metodo"]: m["total"] for m in resumo["por_metodo"]}
    assert por == {"dinheiro": "24.00", "credito": "20.00", "pix_balcao": "13.00"}
    assert resumo["total_recebido"] == "57.00"
    # 100 de fundo + 24 em dinheiro − 50 de sangria = 74,00 esperados.
    assert resumo["dinheiro_esperado"] == "74.00"
    assert t["diferenca"] == "-0.50"
    assert (await client.get("/api/caixa/turnos/atual", headers=h)).json() is None
    r = await client.post(
        f"/api/caixa/turnos/{turno['id']}/fechar", json={"valor_contado": "1.00"}, headers=h
    )
    assert r.json()["erro"] == "turno_ja_fechado"

    # Estorno de pagamento de turno já fechado (conta ainda aberta): permitido,
    # sem mexer no fechamento já feito.
    hg = await logar(client, loja, await criar_usuario(db, loja, "gerente"))
    url = "/api/caixa/pagamentos/{}/estornar"
    cred = await db.scalar(select(Pagamento.id).where(Pagamento.metodo == "credito"))
    r = await client.post(url.format(cred), json={"motivo": "Lançado errado"}, headers=hg)
    assert r.status_code == 200, r.text
    din = await db.scalar(select(Pagamento.id).where(Pagamento.metodo == "dinheiro"))
    # Dinheiro precisa sair de uma gaveta: o gerente abre o caixa dele.
    r = await client.post(url.format(din), json={"motivo": "Devolver"}, headers=hg)
    assert r.json()["erro"] == "turno_fechado"
    tg = await _abrir(client, hg, "50.00")
    r = await client.post(url.format(din), json={"motivo": "Devolver"}, headers=hg)
    assert r.status_code == 200, r.text
    atual = (await client.get("/api/caixa/turnos/atual", headers=hg)).json()
    assert atual["id"] == tg["id"]
    assert atual["resumo"]["estornos_dinheiro"] == "24.00"
    assert atual["resumo"]["dinheiro_esperado"] == "26.00"  # 50 − 24 devolvidos
    assert [m["tipo"] for m in atual["movimentos"]] == ["estorno"]
    # o turno fechado continua com o resumo do fechamento
    antigo = (await client.get(f"/api/caixa/turnos/{turno['id']}", headers=h)).json()
    assert antigo["resumo"]["total_recebido"] == "57.00"
    sessao = (await client.get(f"/api/caixa/sessoes/{s1}", headers=h)).json()
    assert sessao["total_pago"] == "0.00"


# --- Listas, perfis e isolamento ---------------------------------------------


async def test_lista_de_contas_abertas(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, refri, mesa, balcao = await _cenario(db, client)
    await _pedido(client, mesa, (burger, "1"))
    await _pedido(client, balcao, (refri, "1"))
    await client.post(f"/api/publico/{mesa.qr_token}/chamados", json={"tipo": "conta"})
    r = await client.get("/api/caixa/sessoes", headers=h)
    lista = r.json()
    assert [s["ponto"]["identificador"] for s in lista] == ["Mesa 01", "Balcão"]
    assert lista[0]["status"] == "conta_solicitada"
    assert lista[0]["pendente"] == "22.00"


async def test_atendente_nao_entra_no_caixa(client: AsyncClient, db: AsyncSession) -> None:
    _, h, *_ = await _cenario(db, client, perfil="atendente")
    assert (await client.get("/api/caixa/sessoes", headers=h)).status_code == 403
    r = await client.post("/api/caixa/turnos", json={"valor_abertura": "0"}, headers=h)
    assert r.status_code == 403


async def test_juntar_leva_pagamentos(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, _, mesa, _ = await _cenario(db, client)
    await _abrir(client, h)
    m2 = await criar_ponto(db, loja, "Mesa 02")
    s1 = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    s2 = (await _pedido(client, m2, (burger, "1")))["sessao"]["id"]
    await _pagar(client, h, s2, "credito", "10.00")
    r = await client.post(
        "/api/atendente/sessoes/juntar", json={"destino_id": s1, "origens": [s2]}, headers=h
    )
    assert r.json()["total_pago"] == "10.00"
    conta = (await client.get(f"/api/caixa/sessoes/{s1}", headers=h)).json()
    assert len(conta["pagamentos"]) == 1
    assert conta["pendente"] == "34.00"


@pytest.mark.parametrize(
    "metodo,caminho,corpo",
    [
        ("get", "/api/caixa/sessoes/{sessao}", None),
        ("post", "/api/caixa/sessoes/{sessao}/pagamentos", {"metodo": "credito", "valor": "1.00"}),
        ("post", "/api/caixa/sessoes/{sessao}/fechar", None),
        ("put", "/api/caixa/sessoes/{sessao}/taxa", {"cobrar_taxa": False}),
        ("get", "/api/caixa/sessoes/{sessao}/divisao?pessoas=2", None),
        ("post", "/api/caixa/pagamentos/{pagamento}/estornar", {"motivo": "invasão"}),
        ("post", "/api/caixa/turnos/{turno}/fechar", {"valor_contado": "0"}),
        ("get", "/api/caixa/turnos/{turno}", None),
    ],
)
async def test_outra_loja_nao_mexe_no_caixa(  # type: ignore[no-untyped-def]
    client: AsyncClient, db: AsyncSession, metodo, caminho, corpo
) -> None:
    _, h, _, burger, _, mesa, _ = await _cenario(db, client)
    turno = await _abrir(client, h)
    sid = (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"]
    pid = (await _pagar(client, h, sid, "credito", "5.00")).json()["pagamento_id"]
    loja2, *_ = await _cenario(db, client)
    hg2 = await logar(client, loja2, await criar_usuario(db, loja2, "dono"))
    await _abrir(client, hg2)
    url = caminho.format(sessao=sid, pagamento=pid, turno=turno["id"])
    r = await client.request(metodo.upper(), url, json=corpo, headers=hg2)
    assert r.status_code == 404, r.text
    sessao = await db.get(Sessao, sid)
    await db.refresh(sessao)
    assert sessao.total_pago == Decimal("5.00")
    assert sessao.status == "aberta"


# --- Fechamento automático ---------------------------------------------------------------


async def _avancar(client: AsyncClient, h, pid: str, *status: str) -> None:  # type: ignore[no-untyped-def]
    for s in status:
        r = await client.patch(f"/api/painel/pedidos/{pid}", json={"status": s}, headers=h)
        assert r.status_code == 200, r.text


async def test_conta_paga_e_entregue_fecha_sozinha(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, _, mesa, _ = await _cenario(db, client, "gerente")
    await _abrir(client, h)
    ped = await _pedido(client, mesa, (burger, "1"))
    sid = ped["sessao"]["id"]

    # Paga tudo antes de receber: continua aberta (pedido ainda na cozinha).
    r = await _pagar(client, h, sid, "credito", "22.00")
    assert r.status_code == 201, r.text
    s = await db.get(Sessao, ped["sessao"]["id"], populate_existing=True)
    assert s is not None and s.status == "aberta"

    # Entregou o último pedido: fecha sozinha, sem ninguém do caixa.
    await _avancar(client, h, ped["pedido"]["id"], "em_preparo", "pronto", "entregue")
    await db.refresh(s)
    assert s.status == "fechada"
    assert s.fechada_por is None
    ev = await db.scalar(
        select(Evento).where(Evento.tipo == "sessao.fechada", Evento.ref_id == s.id)
    )
    assert ev is not None and ev.dados["automatico"] is True
    # A mesa ficou livre: o próximo pedido abre conta nova.
    assert (await _pedido(client, mesa, (burger, "1")))["sessao"]["id"] != sid


async def test_pagamento_que_completa_fecha_se_ja_entregue(
    client: AsyncClient, db: AsyncSession
) -> None:
    _, h, _, burger, _, mesa, _ = await _cenario(db, client, "gerente")
    await _abrir(client, h)
    ped = await _pedido(client, mesa, (burger, "1"))
    sid = ped["sessao"]["id"]
    await _avancar(client, h, ped["pedido"]["id"], "em_preparo", "pronto", "entregue")

    r = await _pagar(client, h, sid, "credito", "10.00")
    s = await db.get(Sessao, ped["sessao"]["id"], populate_existing=True)
    assert s is not None and s.status == "aberta"  # pagamento parcial
    r = await _pagar(client, h, sid, "debito", "12.00")
    assert r.status_code == 201, r.text
    await db.refresh(s)
    assert s.status == "fechada"


async def test_fechamento_automatico_desligado(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, burger, _, mesa, _ = await _cenario(db, client, "gerente")
    loja.config = {**loja.config, "fechar_conta_paga_auto": False}
    await db.commit()
    await _abrir(client, h)
    ped = await _pedido(client, mesa, (burger, "1"))
    await _avancar(client, h, ped["pedido"]["id"], "em_preparo", "pronto", "entregue")
    r = await _pagar(client, h, ped["sessao"]["id"], "credito", "22.00")
    assert r.status_code == 201, r.text
    s = await db.get(Sessao, ped["sessao"]["id"], populate_existing=True)
    assert s is not None and s.status == "aberta"
