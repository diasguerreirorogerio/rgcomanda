"""Pedido agendado, ambientes, reabrir conta, clientes frequentes e aparelhos."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    ClienteFidelidade,
    Cupom,
    DocumentoFiscal,
    MovimentoFidelidade,
    Sessao,
)
from app.services import agendamento
from app.services.aparelhos import descrever
from app.services.sessao import expirar_sessoes_inativas
from tests.fabrica import chave, criar_loja, criar_ponto, criar_usuario, logar
from tests.test_nfce import FISCAL_FAKE
from tests.test_online import RETIRADA, _cenario
from tests.util_melhorias import abrir_turno, cenario, conta, pagar_e_fechar, pedir

# --- Pedido agendado ----------------------------------------------------------------------


async def _primeiro(client: AsyncClient, token: str, n: int = 0) -> str:
    r = await client.get(f"/api/publico/{token}/agendamento?modalidade=retirada")
    assert r.status_code == 200, r.text
    return [h for d in r.json() for h in d["horarios"]][n]


async def _agendar(client: AsyncClient, token: str, produto, quando: str):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/publico/{token}/pedidos",
        json={
            "itens": [{"produto_id": str(produto.id), "quantidade": "1"}],
            "entrega": {**RETIRADA, "agendado_para": quando},
        },
        headers=chave(),
    )


async def test_horarios_respeitam_a_loja_aberta(db: AsyncSession) -> None:
    loja = await criar_loja(db)
    loja.fuso = "America/Sao_Paulo"
    loja.config = {
        "horario_funcionamento": {"inicio": "18:00", "fim": "20:00", "dias": None},
        "dias_especiais": [{"data": "2026-01-07", "fechado": True}],
        "online": {
            "ativo": True,
            "agendamento": True,
            "agendamento_dias": 2,
            "tempo_retirada_min": 20,
        },
    }
    agora = datetime(2026, 1, 6, 21, 45, tzinfo=UTC)  # 18:45 em São Paulo
    dias = agendamento.horarios(loja, "retirada", agora)
    fuso = timedelta(hours=3)
    locais = {d.isoformat(): [(h - fuso).strftime("%H:%M") for h in v] for d, v in dias}
    # Hoje: só depois de 18:45 + 20 min. Dia 7 é feriado. Dia 8: nada às 18:00,
    # porque a cozinha ainda estaria fechada na hora de começar.
    assert locais == {"2026-01-06": ["19:30"], "2026-01-08": ["18:30", "19:00", "19:30"]}
    assert agendamento.horarios(loja, "entrega", agora) == []


async def test_pedido_agendado_com_loja_fechada(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, token = await _cenario(client, db)
    quando = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    r = await _agendar(client, token, burger, quando)
    assert r.json()["erro"] == "agendamento_desligado"
    assert (await client.get(f"/api/publico/{token}/agendamento?modalidade=retirada")).json() == []

    cfg = (await client.get("/api/admin/online", headers=h)).json()
    r = await client.put("/api/admin/online", json={**cfg, "agendamento": True}, headers=h)
    assert r.json()["agendamento"] is True and r.json()["agendamento_dias"] == 2
    r = await _agendar(client, token, burger, quando)  # hora quebrada
    assert r.json()["erro"] == "horario_indisponivel"

    # Fechada hoje: "o quanto antes" não vale, mas dá para marcar para amanhã.
    hoje = datetime.now(UTC) - timedelta(hours=3)
    await db.refresh(loja)
    loja.config = {
        **loja.config,
        "horario_funcionamento": {"inicio": "00:00", "fim": "23:59", "dias": None},
        "dias_especiais": [{"data": hoje.date().isoformat(), "fechado": True}],
    }
    await db.commit()
    corpo = {"itens": [{"produto_id": str(burger.id), "quantidade": "1"}], "entrega": RETIRADA}
    r = await client.post(f"/api/publico/{token}/pedidos", json=corpo, headers=chave())
    assert r.json()["erro"] == "loja_fechada"
    marcado = await _primeiro(client, token, 3)
    r = await _agendar(client, token, burger, marcado)
    assert r.status_code == 201, r.text
    entrega = r.json()["sessao"]["entrega"]
    assert entrega["agendado_para"] == marcado


async def test_agendado_espera_a_hora_na_cozinha_e_na_impressora(
    client: AsyncClient, db: AsyncSession
) -> None:
    loja, h, burger, token = await _cenario(client, db, agendamento=True)
    marcado = await _primeiro(client, token, 4)
    r = await _agendar(client, token, burger, marcado)
    pid, sid = r.json()["pedido"]["id"], r.json()["sessao"]["id"]
    r = await client.post("/api/admin/impressoras", json={"nome": "Cozinha"}, headers=h)
    ha = {"Authorization": f"Bearer {r.json()['token']}"}
    r = await client.post(f"/api/atendente/pedidos/{pid}/confirmar", headers=h)
    assert r.status_code == 200, r.text

    p = (await client.get("/api/painel/pedidos", headers=h)).json()["pedidos"][0]
    assert p["status"] == "recebido"
    assert p["entrega"]["agendado_para"] == marcado
    preparar = datetime.fromisoformat(p["entrega"]["preparar_em"])
    assert datetime.fromisoformat(marcado) - preparar == timedelta(minutes=20)
    assert (await client.get("/api/impressao/pendentes", headers=ha)).json()["pedidos"] == []

    # Esperar não é ficar parado: não alerta o caixa antes da hora.
    r = await expirar_sessoes_inativas(db, loja, datetime.now(UTC) + timedelta(minutes=30))
    assert r["sinalizadas"] == 0

    s = await db.get(Sessao, sid)
    await db.refresh(s)
    agora = datetime.now(UTC)
    s.entrega = {**s.entrega, "preparar_em": (agora - timedelta(minutes=1)).isoformat()}
    await db.commit()
    saiu = (await client.get("/api/impressao/pendentes", headers=ha)).json()["pedidos"]
    assert [x["id"] for x in saiu] == [pid]
    assert len(saiu[0]["entrega"]["agendado_texto"]) == len("06/01 19:30")


async def test_agendado_sem_preparo_nao_nasce_pronto(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, token = await _cenario(client, db, agendamento=True)
    burger.setor_preparo = "nenhum"
    await db.commit()
    r = await _agendar(client, token, burger, await _primeiro(client, token, 4))
    pid = r.json()["pedido"]["id"]
    r = await client.post(f"/api/atendente/pedidos/{pid}/confirmar", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["pedidos"][0]["status"] == "recebido"


# --- Ambientes ----------------------------------------------------------------------------


async def test_ambiente_das_mesas(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, *_, mesa = await cenario(db, client, perfil="dono")
    lote = {"prefixo": "Varanda", "inicio": 1, "fim": 2, "ambiente": "  Área   externa "}
    r = await client.post("/api/admin/pontos/lote", json=lote, headers=h)
    assert {p["ambiente"] for p in r.json()} == {"Área externa"}
    url = f"/api/admin/pontos/{mesa.id}"
    r = await client.patch(url, json={"ambiente": "Salão"}, headers=h)
    assert r.json()["ambiente"] == "Salão"
    r = await client.patch(url, json={"ativo": True}, headers=h)  # não mexe no ambiente
    assert r.json()["ambiente"] == "Salão"
    mesas = (await client.get("/api/atendente/mesas", headers=h)).json()
    assert {m["identificador"]: m["ambiente"] for m in mesas} == {
        "Mesa 01": "Salão",
        "Varanda 01": "Área externa",
        "Varanda 02": "Área externa",
    }
    assert (await client.patch(url, json={"ambiente": ""}, headers=h)).json()["ambiente"] is None


# --- Reabrir conta ------------------------------------------------------------------------


async def _reabrir(client: AsyncClient, h: dict, sid: str, motivo: str = "Fechei errado"):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/api/caixa/sessoes/{sid}/reabrir", json={"motivo": motivo}, headers=h
    )


async def test_reabrir_desfaz_cashback_e_cupom(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, u, cat, burger, refri, mesa = await cenario(
        db, client, fidelidade={"ativo": True, "pct": "10"}
    )
    cupom = Cupom(loja_id=loja.id, codigo="DEZ", tipo="valor", valor=Decimal("10"))
    cli = ClienteFidelidade(
        loja_id=loja.id, telefone="62999990000", consentido_em=datetime.now(UTC)
    )
    db.add_all([cupom, cli])
    await db.commit()
    sid = (await pedir(client, mesa, (burger, "2")))["sessao"]["id"]
    await abrir_turno(client, h)
    r = await client.post(f"/api/caixa/sessoes/{sid}/cupom", json={"codigo": "DEZ"}, headers=h)
    assert r.status_code == 200, r.text
    await db.execute(update(Sessao).where(Sessao.id == sid).values(cliente_fidelidade_id=cli.id))
    await db.commit()
    assert (await _reabrir(client, h, sid)).json()["erro"] == "conta_nao_fechada"
    await pagar_e_fechar(client, h, sid)
    await db.refresh(cli)
    await db.refresh(cupom)
    ganho = cli.saldo
    assert ganho == Decimal("4.00") and cupom.usos == 1

    assert (await _reabrir(client, h, sid, " x ")).status_code == 422
    r = await _reabrir(client, h, sid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "aberta" and r.json()["pendente"] == "0.00"
    await db.refresh(cli)
    await db.refresh(cupom)
    assert cli.saldo == 0 and cupom.usos == 0

    # A mesa segue na mesma conta; ao fechar de novo, credita uma vez só.
    assert (await pedir(client, mesa, (refri, "2")))["sessao"]["id"] == sid
    await pagar_e_fechar(client, h, sid)
    await db.refresh(cli)
    await db.refresh(cupom)
    assert cli.saldo == Decimal("5.30") and cupom.usos == 1
    movs = list(
        await db.scalars(
            select(MovimentoFidelidade.valor)
            .where(MovimentoFidelidade.cliente_id == cli.id)
            .order_by(MovimentoFidelidade.criado_em)
        )
    )
    assert sum(movs) == cli.saldo and len(movs) == 3

    # Cashback já gasto: não dá para tirar.
    await db.execute(update(ClienteFidelidade).values(saldo=Decimal("1.00")))
    await db.commit()
    assert (await _reabrir(client, h, sid)).json()["erro"] == "cashback_usado"
    assert (await conta(client, h, sid))["status"] == "fechada"


async def test_reabrir_so_gerente_com_mesa_livre_e_no_turno(
    client: AsyncClient, db: AsyncSession
) -> None:
    loja, h, *_, burger, refri, mesa = await cenario(db, client)
    sid = (await pedir(client, mesa, (burger, "1")))["sessao"]["id"]
    turno = await abrir_turno(client, h)
    await pagar_e_fechar(client, h, sid)
    hc = await logar(client, loja, await criar_usuario(db, loja, "caixa"))
    assert (await _reabrir(client, hc, sid)).status_code == 403

    outra = (await pedir(client, mesa, (refri, "1")))["sessao"]["id"]
    assert outra != sid
    assert (await _reabrir(client, h, sid)).json()["erro"] == "mesa_ocupada"
    await pagar_e_fechar(client, h, outra)

    r = await client.post(
        f"/api/caixa/turnos/{turno['id']}/fechar", json={"valor_contado": "126.50"}, headers=h
    )
    assert r.status_code == 200, r.text
    assert (await _reabrir(client, h, sid)).json()["erro"] == "fora_do_turno"
    await abrir_turno(client, h)  # turno novo, conta do turno antigo
    assert (await _reabrir(client, h, sid)).json()["erro"] == "fora_do_turno"


async def test_reabrir_e_nfce(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, *_, burger, refri, mesa = await cenario(db, client, fiscal=FISCAL_FAKE)
    sid = (await pedir(client, mesa, (burger, "1")))["sessao"]["id"]
    await abrir_turno(client, h)
    await pagar_e_fechar(client, h, sid)
    r = await _reabrir(client, h, sid)  # nota ainda na fila: sai dela
    assert r.status_code == 200, r.text
    assert await db.scalar(select(DocumentoFiscal.id)) is None
    await pagar_e_fechar(client, h, sid)
    r = await client.post(f"/api/caixa/sessoes/{sid}/nfce", headers=h)
    assert r.json()["nfce"]["status"] == "autorizada"
    assert (await _reabrir(client, h, sid)).json()["erro"] == "nota_emitida"


async def test_reabrir_nao_alcanca_outra_loja(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, *_, burger, refri, mesa = await cenario(db, client)
    sid = (await pedir(client, mesa, (burger, "1")))["sessao"]["id"]
    await abrir_turno(client, h)
    await pagar_e_fechar(client, h, sid)
    outra = await criar_loja(db)
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono"))
    assert (await _reabrir(client, ho, sid)).status_code == 404


# --- Clientes ----------------------------------------------------------------------------


async def test_clientes_frequentes_e_sumidos(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, *_ = await cenario(db, client)
    ponto = await criar_ponto(db, loja, "Mesa 09")
    agora = datetime.now(UTC)

    async def cliente(nome: str, tel: str, dias: list[int]) -> None:
        c = ClienteFidelidade(loja_id=loja.id, nome=nome, telefone=tel, consentido_em=agora)
        db.add(c)
        await db.flush()
        for i, d in enumerate(dias):
            db.add(
                Sessao(
                    loja_id=loja.id,
                    ponto_id=ponto.id,
                    status="fechada",
                    token_acesso=f"{tel}-{i}-aaaaaaaaaaaaaaaa",
                    total=Decimal("50.00"),
                    fechada_em=agora - timedelta(days=d),
                    cliente_fidelidade_id=c.id,
                )
            )

    await cliente("Ana", "62911110000", [1, 10, 20])
    await cliente("Bia", "62922220000", [40, 60])
    await cliente("Caio", "62933330000", [45])
    await cliente("Duda", "62944440000", [])
    await db.commit()

    async def nomes(filtro: str) -> list[str]:
        r = await client.get(f"/api/admin/fidelidade/clientes?filtro={filtro}", headers=h)
        assert r.status_code == 200, r.text
        return [c["nome"] for c in r.json()]

    assert set(await nomes("todos")) == {"Ana", "Bia", "Caio", "Duda"}
    assert await nomes("frequentes") == ["Ana"]
    assert await nomes("sumidos") == ["Bia"]
    r = await client.get("/api/admin/fidelidade/clientes?busca=ana", headers=h)
    ana = r.json()[0]
    assert (ana["visitas"], ana["gasto"]) == (3, "150.00")

    r = await client.get("/api/admin/fidelidade/clientes.csv?filtro=sumidos", headers=h)
    linhas = r.text.strip().splitlines()
    assert len(linhas) == 2
    assert linhas[1].startswith("62922220000;Bia;2;100,00;0,00;")


# --- Aparelhos ---------------------------------------------------------------------------


def test_descreve_o_aparelho() -> None:
    assert (
        descrever(
            "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36"
        )
        == "Chrome · Android"
    )
    assert (
        descrever("Mozilla/5.0 (Windows NT 10.0) Chrome/130.0 Safari/537.36 Edg/130.0")
        == "Edge · Windows"
    )
    assert descrever("curl/8") is None and descrever(None) is None


async def test_aparelhos_conectados(client: AsyncClient, db: AsyncSession) -> None:
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja, "dono")
    client.headers["user-agent"] = "Mozilla/5.0 (Linux; Android 14) Chrome/130.0"
    await logar(client, loja, u)
    celular = client.cookies.get("rgc_refresh")
    client.headers["user-agent"] = "Mozilla/5.0 (Windows NT 10.0) Firefox/130.0"
    h = await logar(client, loja, u)
    await client.post("/api/auth/refresh")  # girar o token não vira outro aparelho

    lista = (await client.get("/api/auth/aparelhos", headers=h)).json()
    assert [(a["aparelho"], a["atual"]) for a in lista] == [
        ("Firefox · Windows", True),
        ("Chrome · Android", False),
    ]

    # Outro usuário não encerra o meu acesso.
    v = await criar_usuario(db, loja, "caixa")
    pc = client.cookies.get("rgc_refresh")
    hv = await logar(client, loja, v)
    r = await client.delete(f"/api/auth/aparelhos/{lista[1]['id']}", headers=hv)
    assert r.status_code == 404

    client.cookies.clear()
    client.cookies.set("rgc_refresh", pc)
    r = await client.post("/api/auth/aparelhos/encerrar-outros", headers=h)
    assert r.json() == {"encerrados": 1}
    client.cookies.clear()
    client.cookies.set("rgc_refresh", celular)
    assert (await client.post("/api/auth/refresh")).status_code == 401
    client.cookies.clear()
    client.cookies.set("rgc_refresh", pc)
    assert (await client.post("/api/auth/refresh")).status_code == 200
