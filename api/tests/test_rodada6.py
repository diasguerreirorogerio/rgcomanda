"""Horários extras e dias especiais, limite por dia, observações rápidas,
comparação de períodos e resultado do período."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ComboItem,
    ContaPagar,
    FichaTecnica,
    Insumo,
    Loja,
    MovimentoEstoque,
    Pedido,
)
from app.services.horarios import aberta_em, aviso_do_dia, proxima_abertura
from tests.fabrica import chave, criar_produto
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir

D = Decimal
SP = ZoneInfo("America/Sao_Paulo")
HOJE = lambda: datetime.now(SP).date()  # noqa: E731


def _loja(**config: object) -> Loja:
    return Loja(nome="X", slug="x", fuso="America/Sao_Paulo", config=config)


def _em(dia: int, hora: int, minuto: int = 0) -> datetime:
    return datetime(2026, 12, dia, hora, minuto, tzinfo=SP)


# --- Horários -------------------------------------------------------------------------


def test_horarios_extras_por_dia_da_semana() -> None:
    # 21/12/2026 é segunda; 26 é sábado; 27, domingo.
    loja = _loja(
        horario_funcionamento={"inicio": "07:00", "fim": "18:00", "dias": [0, 1, 2, 3, 4]},
        horarios_extras=[{"inicio": "18:00", "fim": "02:00", "dias": [5]}],
    )
    assert aberta_em(loja, _em(21, 7))
    assert not aberta_em(loja, _em(21, 18))
    assert not aberta_em(loja, _em(26, 12))
    assert aberta_em(loja, _em(26, 23))
    assert aberta_em(loja, _em(27, 1, 59))  # janela de sábado passou da meia-noite
    assert not aberta_em(loja, _em(27, 2))
    assert proxima_abertura(loja, _em(27, 10)) == _em(28, 7)
    assert proxima_abertura(loja, _em(21, 8)) is None


def test_dia_especial_vale_no_lugar_do_horario_normal() -> None:
    loja = _loja(
        horario_funcionamento={"inicio": "18:00", "fim": "02:00", "dias": None},
        dias_especiais=[
            {"data": "2026-12-24", "fechado": False, "inicio": "10:00", "fim": "15:00"},
            {"data": "2026-12-25", "fechado": True, "motivo": "Natal"},
        ],
    )
    assert aberta_em(loja, _em(24, 1))  # ainda é o expediente do dia 23
    assert aberta_em(loja, _em(24, 11))
    assert not aberta_em(loja, _em(24, 19))
    assert not aberta_em(loja, _em(25, 1))
    assert not aberta_em(loja, _em(25, 20))
    assert aviso_do_dia(loja, _em(25, 20)) == "Natal"
    assert aviso_do_dia(loja, _em(26, 20)) is None
    assert proxima_abertura(loja, _em(24, 16)) == _em(26, 18)


def test_feriado_em_loja_sem_horario() -> None:
    loja = _loja(dias_especiais=[{"data": "2026-12-25", "fechado": True}])
    assert aberta_em(loja, _em(24, 23, 59))
    assert not aberta_em(loja, _em(25, 0))
    assert proxima_abertura(loja, _em(25, 9)) == _em(26, 0)


async def test_feriado_bloqueia_o_pedido_do_cliente(db: AsyncSession, client: AsyncClient) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client)
    cfg = (await client.get("/api/admin/config", headers=h)).json()
    assert cfg["horarios_extras"] == [] and cfg["dias_especiais"] == []
    # Hoje e amanhã, para o teste não depender da virada do dia.
    dias = [
        {"data": (HOJE() + timedelta(days=n)).isoformat(), "fechado": True, "motivo": "Feriado"}
        for n in (1, 0)
    ]
    r = await client.put("/api/admin/config", json={**cfg, "dias_especiais": dias}, headers=h)
    assert r.status_code == 200, r.text
    assert [d["data"] for d in r.json()["dias_especiais"]] == sorted(d["data"] for d in dias)

    loja = (await client.get(f"/api/publico/{mesa.qr_token}")).json()["loja"]
    assert loja["aberta"] is False
    assert loja["aviso_dia"] == "Feriado"
    assert datetime.fromisoformat(loja["abre_em"]) > datetime.now(UTC)
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/pedidos",
        json={"itens": [{"produto_id": str(burger.id), "quantidade": "1"}]},
        headers=chave(),
    )
    assert r.status_code == 409 and r.json()["erro"] == "loja_fechada"

    for ruins in (
        [dias[0], dias[0]],  # data repetida
        [{"data": "2026-12-24", "fechado": False}],  # sem horário
        [{"data": "2026-12-24", "fechado": False, "inicio": "9h", "fim": "12:00"}],
    ):
        r = await client.put("/api/admin/config", json={**cfg, "dias_especiais": ruins}, headers=h)
        assert r.status_code == 422, ruins


# --- Limite por dia -------------------------------------------------------------------


async def _limitar(client: AsyncClient, h: dict, produto, limite: int | None) -> None:  # type: ignore[no-untyped-def]
    r = await client.patch(
        f"/api/admin/produtos/{produto.id}", json={"limite_dia": limite}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json()["limite_dia"] == limite


async def _no_cardapio(client: AsyncClient, mesa, nome: str) -> dict:  # type: ignore[no-untyped-def]
    r = await client.get(f"/api/publico/{mesa.qr_token}/cardapio")
    return next(p for c in r.json()["categorias"] for p in c["produtos"] if p["nome"] == nome)


async def _tentar(client: AsyncClient, mesa, produto, q: str):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/publico/{mesa.qr_token}/pedidos",
        json={"itens": [{"produto_id": str(produto.id), "quantidade": q}]},
        headers=chave(),
    )


async def test_limite_do_dia(db: AsyncSession, client: AsyncClient) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client)
    assert "restam" not in await _no_cardapio(client, mesa, "Burger")
    await _limitar(client, h, burger, 3)
    assert (await _no_cardapio(client, mesa, "Burger"))["restam"] == "3"

    feito = await pedir(client, mesa, (burger, "2"))
    assert (await _no_cardapio(client, mesa, "Burger"))["restam"] == "1"
    r = await _tentar(client, mesa, burger, "2")
    assert r.status_code == 409
    item = r.json()["detalhes"]["itens"][0]
    assert item["erro"] == "limite_do_dia" and "mais 1" in item["mensagem"]

    await pedir(client, mesa, (burger, "1"))
    p = await _no_cardapio(client, mesa, "Burger")
    assert p["restam"] == "0" and p["disponivel"] is False
    r = await _tentar(client, mesa, burger, "1")
    assert "acabou por hoje" in r.json()["detalhes"]["itens"][0]["mensagem"]

    # Cancelar devolve a vaga; o que foi vendido ontem não conta.
    item_id = feito["pedido"]["itens"][0]["id"]
    r = await client.post(
        f"/api/atendente/itens/{item_id}/cancelar", json={"motivo": "desistiu"}, headers=h
    )
    assert r.status_code == 200, r.text
    assert (await _no_cardapio(client, mesa, "Burger"))["restam"] == "2"
    await db.execute(update(Pedido).values(data_ref=HOJE() - timedelta(days=1)))
    await db.commit()
    assert (await _no_cardapio(client, mesa, "Burger"))["restam"] == "3"

    await _limitar(client, h, burger, None)
    assert "restam" not in await _no_cardapio(client, mesa, "Burger")


async def test_ultima_unidade_vai_para_um_pedido_so(db: AsyncSession, client: AsyncClient) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client)
    await _limitar(client, h, burger, 1)
    rs = await asyncio.gather(*(_tentar(client, mesa, burger, "1") for _ in range(4)))
    assert sorted(r.status_code for r in rs) == [201, 409, 409, 409]


async def test_limite_conta_a_parte_do_combo(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, _, mesa = await cenario(db, client)
    combo = await criar_produto(db, loja, cat, "Combo duplo", preco=D("35.00"))
    db.add(ComboItem(loja_id=loja.id, combo_id=combo.id, produto_id=burger.id, quantidade=D("2")))
    await db.commit()
    await _limitar(client, h, burger, 3)
    await pedir(client, mesa, (combo, "1"))
    assert (await _no_cardapio(client, mesa, "Burger"))["restam"] == "1"
    r = await _tentar(client, mesa, combo, "1")
    assert r.status_code == 409
    assert r.json()["detalhes"]["itens"][0]["produto_id"] == str(combo.id)


# --- Observações rápidas ----------------------------------------------------------------


async def test_observacoes_rapidas(db: AsyncSession, client: AsyncClient) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client)
    url = f"/api/admin/produtos/{burger.id}"
    r = await client.patch(
        url,
        json={"observacoes_rapidas": [" sem  cebola ", "Sem cebola", "", "bem passado"]},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["observacoes_rapidas"] == ["sem cebola", "bem passado"]
    p = await _no_cardapio(client, mesa, "Burger")
    assert p["observacoes_rapidas"] == ["sem cebola", "bem passado"]
    r = await client.post(f"{url}/duplicar", headers=h)
    assert r.json()["observacoes_rapidas"] == ["sem cebola", "bem passado"]
    for ruim in (["x" * 41], [str(n) for n in range(9)]):
        r = await client.patch(url, json={"observacoes_rapidas": ruim}, headers=h)
        assert r.status_code == 422


# --- Comparação e resultado -------------------------------------------------------------


async def test_relatorio_traz_o_periodo_anterior(db: AsyncSession, client: AsyncClient) -> None:
    _, h, _, _, burger, _, mesa = await cenario(db, client)
    p1 = await pedir(client, mesa, (burger, "2"))
    await pedir(client, mesa, (burger, "3"))
    await db.execute(
        update(Pedido)
        .where(Pedido.numero == p1["pedido"]["numero"])
        .values(criado_em=Pedido.criado_em - timedelta(days=7), data_ref=HOJE() - timedelta(days=7))
    )
    await db.commit()
    de = (HOJE() - timedelta(days=6)).isoformat()
    r = await client.get(f"/api/admin/relatorios?de={de}&ate={HOJE().isoformat()}", headers=h)
    corpo = r.json()
    assert corpo["resumo"]["vendas"] == "60.00"
    assert corpo["anterior"]["vendas"] == "40.00"
    assert corpo["anterior"]["ate"] == (HOJE() - timedelta(days=7)).isoformat()
    assert corpo["anterior"]["de"] == (HOJE() - timedelta(days=13)).isoformat()


async def test_resultado_do_periodo(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, u, _, burger, refri, mesa = await cenario(
        db,
        client,
        taxa_servico_pct="10",
        conferencia={"credito": {"taxa_pct": "5.00", "prazo_dias": 30}},
    )
    pao = Insumo(loja_id=loja.id, nome="Pão", unidade="un", ultimo_custo=D("3.00"), saldo=D("30"))
    db.add(pao)
    await db.flush()
    db.add(FichaTecnica(loja_id=loja.id, produto_id=burger.id, insumo_id=pao.id, quantidade=D("1")))

    def conta(descricao: str, valor: str, vencimento: date, status: str = "aberta") -> ContaPagar:
        c = ContaPagar(
            loja_id=loja.id,
            descricao=descricao,
            valor=D(valor),
            vencimento=vencimento,
            status=status,
        )
        db.add(c)
        return c

    conta("Aluguel", "12.00", HOJE())
    conta("Engano", "500.00", HOJE(), "cancelada")
    conta("Mês passado", "70.00", HOJE() - timedelta(days=60))
    compra = conta("Compra de pão", "90.00", HOJE())
    await db.flush()
    db.add(
        MovimentoEstoque(
            loja_id=loja.id,
            insumo_id=pao.id,
            tipo="entrada",
            quantidade=D("30"),
            saldo_apos=D("30"),
            conta_pagar_id=compra.id,
        )
    )
    await db.commit()

    await abrir_turno(client, h)
    p = await pedir(client, mesa, (burger, "2"), (refri, "1"))
    await pagar_e_fechar(client, h, p["sessao"]["id"], "credito")

    r = await client.get("/api/admin/resultado", headers=h)
    assert r.status_code == 200, r.text
    corpo = r.json()
    linhas = {i["codigo"]: i["valor"] for i in corpo["linhas"]}
    # 46,50 + 10% = 51,15; crédito 5% = 2,56; CMV 2 × 3,00; contas só o aluguel.
    assert linhas == {
        "receita": "51.15",
        "taxas": "-2.56",
        "cmv": "-6.00",
        "servico": "-4.65",
        "comissoes": "0.00",
        "entregas": "0.00",
        "despesas": "-12.00",
    }
    assert corpo["resultado"] == "25.94"
    assert corpo["resultado_pct"] == "50.7"
    assert corpo["produtos_sem_custo"] == 1  # o refri não tem ficha
    assert [c["descricao"] for c in corpo["despesas"]] == ["Aluguel"]


async def test_resultado_e_so_do_gerente(db: AsyncSession, client: AsyncClient) -> None:
    _, h, *_ = await cenario(db, client, "caixa")
    assert (await client.get("/api/admin/resultado", headers=h)).status_code == 403
