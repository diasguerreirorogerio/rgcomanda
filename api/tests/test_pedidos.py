"""Regras 6.1 e 6.2: sessão, pedido, idempotência, preço do servidor e adicionais."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    GrupoAdicional,
    Loja,
    OpcaoAdicional,
    Pedido,
    PedidoItem,
    Produto,
    ProdutoGrupoAdicional,
    Sessao,
)
from tests.fabrica import chave, criar_categoria, criar_loja, criar_ponto, criar_produto


def _url(ponto, resto: str = "") -> str:  # type: ignore[no-untyped-def]
    return f"/api/publico/{ponto.qr_token}{resto}"


async def _cenario(db: AsyncSession, **cfg):  # type: ignore[no-untyped-def]
    """Loja com um burger (R$ 20) com grupos Ponto (1 obrigatório) e Extras (0–2)."""
    loja = await criar_loja(db)
    if cfg:
        loja.config = {**loja.config, **cfg}
        await db.commit()
    cat = await criar_categoria(db, loja, "Lanches")
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    refri = await criar_produto(
        db, loja, cat, "Refri lata", preco=Decimal("6.50"), setor_preparo="nenhum"
    )
    ponto_g = GrupoAdicional(
        loja_id=loja.id, nome="Ponto", min_escolhas=1, max_escolhas=1, obrigatorio=True
    )
    extras = GrupoAdicional(loja_id=loja.id, nome="Extras", min_escolhas=0, max_escolhas=2)
    db.add_all([ponto_g, extras])
    await db.flush()
    op = {}
    for g, nome, preco in [
        (ponto_g, "Mal passado", "0"),
        (ponto_g, "Bem passado", "0"),
        (extras, "Bacon", "4.00"),
        (extras, "Ovo", "2.50"),
        (extras, "Cheddar", "3.00"),
    ]:
        o = OpcaoAdicional(loja_id=loja.id, grupo_id=g.id, nome=nome, preco_extra=Decimal(preco))
        db.add(o)
        op[nome] = o
    db.add_all(
        [
            ProdutoGrupoAdicional(loja_id=loja.id, produto_id=burger.id, grupo_id=ponto_g.id),
            ProdutoGrupoAdicional(
                loja_id=loja.id, produto_id=burger.id, grupo_id=extras.id, ordem=1
            ),
        ]
    )
    await db.commit()
    mesa = await criar_ponto(db, loja, "Mesa 01")
    return loja, mesa, burger, refri, {k: str(v.id) for k, v in op.items()}


def _burger(burger, op, *opcoes: str, qtd: str = "1", **extra):  # type: ignore[no-untyped-def]
    return {
        "produto_id": str(burger.id),
        "quantidade": qtd,
        "opcoes": [op[o] for o in opcoes],
        **extra,
    }


# --- Abertura do QR ------------------------------------------------------------------


async def test_ler_qr_da_mesa_ocupa_a_mesa(client: AsyncClient, db):
    """Regra 6.1: ao abrir o QR, reaproveita a sessão aberta ou cria uma."""
    loja, mesa, *_ = await _cenario(db)
    r = await client.get(_url(mesa))
    assert r.status_code == 200
    c = r.json()
    assert c["loja"]["nome"] == loja.nome and c["loja"]["aberta"] is True
    assert c["ponto"] == {"tipo": "mesa", "identificador": "Mesa 01"}
    assert c["sessao"]["status"] == "aberta" and c["sessao"]["total"] == "0.00"
    assert "qr_token" not in r.text and str(loja.id) not in r.text
    # outro celular na mesma mesa: mesma sessão, nenhuma nova
    assert (await client.get(_url(mesa))).json()["sessao"]["id"] == c["sessao"]["id"]
    assert await db.scalar(select(func.count()).select_from(Sessao)) == 1


@pytest.mark.parametrize("token", ["curto", "x" * 30, "y" * 200])
async def test_qr_invalido(client: AsyncClient, db, token):
    r = await client.get(f"/api/publico/{token}")
    assert r.status_code == 404
    assert r.json()["erro"] == "qr_invalido"


async def test_qr_de_ponto_ou_loja_inativos(client: AsyncClient, db):
    loja, mesa, *_ = await _cenario(db)
    mesa.ativo = False
    await db.commit()
    assert (await client.get(_url(mesa))).json()["erro"] == "qr_invalido"
    mesa.ativo = True
    loja.ativo = False
    await db.commit()
    assert (await client.get(_url(mesa, "/cardapio"))).json()["erro"] == "qr_invalido"


async def test_cardapio_pelo_qr(client: AsyncClient, db):
    loja, mesa, burger, *_ = await _cenario(db)
    r = await client.get(_url(mesa, "/cardapio"))
    assert r.status_code == 200
    assert r.json()["categorias"][0]["produtos"][0]["nome"] == "Burger"
    r2 = await client.get(_url(mesa, "/cardapio"), headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304


# --- Envio ---------------------------------------------------------------------------


async def test_pedido_calcula_preco_no_servidor(client: AsyncClient, db):
    _, mesa, burger, refri, op = await _cenario(db)
    corpo = {
        "itens": [
            # preço enviado pelo navegador é ignorado
            _burger(burger, op, "Mal passado", "Bacon", "Ovo", qtd="2", preco="0.01"),
            {"produto_id": str(refri.id), "quantidade": "3"},
        ],
        "observacao": "  sem pressa ",
        "total": "1.00",
    }
    r = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    c = r.json()
    p = c["pedido"]
    # (20 + 4 + 2,50) × 2 = 53,00 ; 6,50 × 3 = 19,50
    assert [i["total"] for i in p["itens"]] == ["53.00", "19.50"]
    assert p["total"] == "72.50"
    assert p["numero"] == 1 and p["origem"] == "qr" and p["observacao"] == "sem pressa"
    assert p["itens"][0]["preco_unitario"] == "20.00"
    assert [(a["grupo"], a["nome"], a["preco_extra"]) for a in p["itens"][0]["adicionais"]] == [
        ("Ponto", "Mal passado", "0.00"),
        ("Extras", "Bacon", "4.00"),
        ("Extras", "Ovo", "2.50"),
    ]
    s = c["sessao"]
    # taxa de serviço padrão de 10% em mesa
    assert (s["subtotal"], s["taxa_servico"], s["total"]) == ("72.50", "7.25", "79.75")
    assert (s["desconto"], s["total_pago"]) == ("0.00", "0.00")
    assert c["sessao_token"] is None


async def test_pedido_exige_idempotency_key(client: AsyncClient, db):
    _, mesa, _, refri, _ = await _cenario(db)
    corpo = {"itens": [{"produto_id": str(refri.id)}]}
    r = await client.post(_url(mesa, "/pedidos"), json=corpo)
    assert r.status_code == 400
    assert r.json()["erro"] == "idempotency_key_obrigatoria"


async def test_mesma_chave_nao_duplica(client: AsyncClient, db):
    _, mesa, _, refri, _ = await _cenario(db)
    corpo = {"itens": [{"produto_id": str(refri.id)}]}
    h = chave()
    r1 = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=h)
    r2 = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=h)
    assert (r1.status_code, r2.status_code) == (201, 200)
    assert r1.json()["pedido"]["id"] == r2.json()["pedido"]["id"]
    assert await db.scalar(select(func.count()).select_from(Pedido)) == 1


async def test_mesma_chave_em_paralelo_nao_duplica(client: AsyncClient, db):
    _, mesa, _, refri, _ = await _cenario(db)
    corpo = {"itens": [{"produto_id": str(refri.id)}]}
    h = chave()
    rs = await asyncio.gather(
        *[client.post(_url(mesa, "/pedidos"), json=corpo, headers=h) for _ in range(5)]
    )
    assert sorted(r.status_code for r in rs) == [200, 200, 200, 200, 201]
    assert len({r.json()["pedido"]["id"] for r in rs}) == 1
    assert await db.scalar(select(func.count()).select_from(Pedido)) == 1
    assert await db.scalar(select(func.count()).select_from(Sessao)) == 1


async def test_chave_de_outro_ponto_e_recusada(client: AsyncClient, db):
    loja, mesa, _, refri, _ = await _cenario(db)
    outra = await criar_ponto(db, loja, "Mesa 02")
    corpo = {"itens": [{"produto_id": str(refri.id)}]}
    h = chave()
    assert (await client.post(_url(mesa, "/pedidos"), json=corpo, headers=h)).status_code == 201
    r = await client.post(_url(outra, "/pedidos"), json=corpo, headers=h)
    assert r.status_code == 409 and r.json()["erro"] == "idempotency_key_em_uso"


async def test_mesa_reaproveita_sessao_e_numera_por_dia(client: AsyncClient, db):
    _, mesa, _, refri, _ = await _cenario(db)
    corpo = {"itens": [{"produto_id": str(refri.id)}]}
    r1 = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
    r2 = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
    assert r1.json()["sessao"]["id"] == r2.json()["sessao"]["id"]
    assert [r1.json()["pedido"]["numero"], r2.json()["pedido"]["numero"]] == [1, 2]
    assert r2.json()["sessao"]["subtotal"] == "13.00"
    assert len(r2.json()["sessao"]["pedidos"]) == 2

    r = await client.get(_url(mesa, "/sessao"))
    assert r.status_code == 200 and len(r.json()["pedidos"]) == 2
    assert (await client.get(_url(mesa))).json()["sessao"]["id"] == r1.json()["sessao"]["id"]


async def test_sessao_fechada_abre_outra(client: AsyncClient, db):
    _, mesa, _, refri, _ = await _cenario(db)
    corpo = {"itens": [{"produto_id": str(refri.id)}]}
    r1 = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
    await db.execute(update(Sessao).values(status="fechada"))
    await db.commit()
    nova = (await client.get(_url(mesa))).json()["sessao"]
    assert nova["id"] != r1.json()["sessao"]["id"] and nova["total"] == "0.00"
    r2 = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
    assert r2.json()["sessao"]["id"] == nova["id"]


async def test_numero_recomeca_no_dia_seguinte(db):
    from app.services.pedido import _proximo_numero

    loja, *_ = await _cenario(db)
    hoje = datetime(2026, 3, 10, 15, tzinfo=UTC)
    assert (await _proximo_numero(db, loja, hoje))[1] == 1
    assert (await _proximo_numero(db, loja, hoje))[1] == 2
    # 02:30 UTC do dia 11 ainda é dia 10 em São Paulo (UTC−3)
    assert (await _proximo_numero(db, loja, datetime(2026, 3, 11, 2, 30, tzinfo=UTC)))[1] == 3
    amanha = await _proximo_numero(db, loja, datetime(2026, 3, 11, 12, tzinfo=UTC))
    assert amanha == (datetime(2026, 3, 11).date(), 1)


async def test_balcao_cria_sessao_por_pedido(client: AsyncClient, db):
    loja, _, _, refri, _ = await _cenario(db)
    balcao = await criar_ponto(db, loja, "Balcão", tipo="balcao")
    corpo = {"itens": [{"produto_id": str(refri.id)}], "nome_cliente": "Ana"}
    r1 = await client.post(_url(balcao, "/pedidos"), json=corpo, headers=chave())
    r2 = await client.post(_url(balcao, "/pedidos"), json=corpo, headers=chave())
    s1, s2 = r1.json(), r2.json()
    assert s1["sessao"]["id"] != s2["sessao"]["id"]
    assert s1["sessao"]["taxa_servico"] == "0.00"  # taxa de serviço só em mesa
    assert s1["sessao"]["nome_cliente"] == "Ana"
    assert s1["sessao_token"] and s1["sessao_token"] != s2["sessao_token"]

    # Sem o token o aparelho não vê pedidos de outros clientes do balcão.
    assert (await client.get(_url(balcao))).json()["sessao"] is None
    assert (await client.get(_url(balcao, "/sessao"))).status_code == 404
    r = await client.get(_url(balcao, "/sessao"), headers={"X-Sessao": s1["sessao_token"]})
    assert r.json()["id"] == s1["sessao"]["id"]


# --- Validação por item --------------------------------------------------------------


async def _erros(client, mesa, itens):  # type: ignore[no-untyped-def]
    r = await client.post(_url(mesa, "/pedidos"), json={"itens": itens}, headers=chave())
    assert r.status_code == 409, r.text
    assert r.json()["erro"] == "itens_invalidos"
    return [(e["indice"], e["erro"]) for e in r.json()["detalhes"]["itens"]]


async def test_adicionais_validados(client: AsyncClient, db):
    _, mesa, burger, refri, op = await _cenario(db)
    erros = await _erros(
        client,
        mesa,
        [
            _burger(burger, op, "Bacon"),  # falta o ponto (obrigatório)
            _burger(burger, op, "Mal passado", "Bem passado"),  # 2 no grupo de 1
            _burger(burger, op, "Mal passado", "Bacon", "Ovo", "Cheddar"),  # 3 extras > 2
            _burger(burger, op, "Mal passado", "Bacon", "Bacon"),  # repetido
            {"produto_id": str(refri.id), "opcoes": [op["Bacon"]]},  # opção de outro produto
            _burger(burger, op, "Mal passado", "Cheddar"),  # válido
        ],
    )
    assert erros == [(i, "adicionais_invalidos") for i in range(5)]
    assert await db.scalar(select(func.count()).select_from(Pedido)) == 0


async def test_opcao_esgotada_recusada(client: AsyncClient, db):
    _, mesa, burger, _, op = await _cenario(db)
    await db.execute(
        update(OpcaoAdicional).where(OpcaoAdicional.nome == "Bacon").values(disponivel=False)
    )
    await db.commit()
    assert await _erros(client, mesa, [_burger(burger, op, "Mal passado", "Bacon")]) == [
        (0, "adicionais_invalidos")
    ]


async def test_produto_indisponivel_inexistente_ou_de_outra_loja(client: AsyncClient, db):
    _, mesa, burger, refri, op = await _cenario(db)
    refri.disponivel = False
    outra = await criar_loja(db)
    alheio = await criar_produto(db, outra, await criar_categoria(db, outra))
    await db.commit()
    erros = await _erros(
        client,
        mesa,
        [
            {"produto_id": str(refri.id)},
            {"produto_id": str(alheio.id)},
            {"produto_id": "00000000-0000-0000-0000-000000000000"},
            _burger(burger, op, "Mal passado"),
        ],
    )
    assert erros == [
        (0, "produto_indisponivel"),
        (1, "produto_inexistente"),
        (2, "produto_inexistente"),
    ]


async def test_categoria_inativa_ou_fora_do_horario(client: AsyncClient, db):
    loja, mesa, _, _, _ = await _cenario(db)
    oculta = await criar_categoria(db, loja, "Oculta", ativo=False)
    p1 = await criar_produto(db, loja, oculta, "P1")
    agora = datetime.now(UTC).astimezone()
    # janela de 1 minuto daqui a 2 horas: fora agora
    inicio = (datetime.now(UTC) + timedelta(hours=2)).astimezone(
        __import__("zoneinfo").ZoneInfo(loja.fuso)
    )
    fim = inicio + timedelta(minutes=1)
    cafe = await criar_categoria(
        db,
        loja,
        "Café",
        horario_disponivel={"inicio": inicio.strftime("%H:%M"), "fim": fim.strftime("%H:%M")},
    )
    p2 = await criar_produto(db, loja, cafe, "Pão na chapa")
    assert agora
    erros = await _erros(client, mesa, [{"produto_id": str(p1.id)}, {"produto_id": str(p2.id)}])
    assert erros == [(0, "produto_indisponivel"), (1, "fora_do_horario")]


async def test_quantidade(client: AsyncClient, db):
    loja, mesa, _, refri, _ = await _cenario(db)
    cat = await criar_categoria(db, loja, "Por quilo")
    kg = await criar_produto(
        db, loja, cat, "Buffet", preco=Decimal("69.90"), unidade="kg", setor_preparo="nenhum"
    )
    erros = await _erros(
        client,
        mesa,
        [
            {"produto_id": str(refri.id), "quantidade": "1.5"},
            {"produto_id": str(refri.id), "quantidade": "100"},
            {"produto_id": str(kg.id), "quantidade": "0.455"},
        ],
    )
    assert erros == [(0, "quantidade_invalida"), (1, "quantidade_invalida")]

    r = await client.post(
        _url(mesa, "/pedidos"),
        json={"itens": [{"produto_id": str(kg.id), "quantidade": "0.455"}]},
        headers=chave(),
    )
    # 69,90 × 0,455 = 31,8045 → 31,80
    assert r.json()["pedido"]["itens"][0]["total"] == "31.80"

    for q in ["0", "-1", "1.2345", "abc"]:
        r = await client.post(
            _url(mesa, "/pedidos"),
            json={"itens": [{"produto_id": str(kg.id), "quantidade": q}]},
            headers=chave(),
        )
        assert r.status_code == 422, q


async def test_pedido_vazio_ou_grande_demais(client: AsyncClient, db):
    _, mesa, _, refri, _ = await _cenario(db)
    r = await client.post(_url(mesa, "/pedidos"), json={"itens": []}, headers=chave())
    assert r.status_code == 422
    itens = [{"produto_id": str(refri.id)}] * 51
    r = await client.post(_url(mesa, "/pedidos"), json={"itens": itens}, headers=chave())
    assert r.status_code == 422


# --- Status inicial ------------------------------------------------------------------


async def test_status_recebido_e_pronto_para_setor_nenhum(client: AsyncClient, db):
    _, mesa, burger, refri, op = await _cenario(db)
    r = await client.post(
        _url(mesa, "/pedidos"),
        json={"itens": [{"produto_id": str(refri.id)}]},
        headers=chave(),
    )
    assert r.json()["pedido"]["status"] == "pronto"
    r = await client.post(
        _url(mesa, "/pedidos"),
        json={"itens": [{"produto_id": str(refri.id)}, _burger(burger, op, "Mal passado")]},
        headers=chave(),
    )
    p = r.json()["pedido"]
    assert p["status"] == "recebido"
    assert [i["setor_preparo"] for i in p["itens"]] == ["nenhum", "cozinha"]


async def test_confirmacao_do_primeiro_pedido(client: AsyncClient, db):
    _, mesa, burger, _, op = await _cenario(db, exigir_confirmacao_primeiro_pedido=True)
    corpo = {"itens": [_burger(burger, op, "Mal passado")]}
    r1 = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
    r2 = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
    assert [r1.json()["pedido"]["status"], r2.json()["pedido"]["status"]] == [
        "aguardando_confirmacao",
        "aguardando_confirmacao",
    ]
    # Depois que o atendente aceita um pedido da sessão, os seguintes vão direto.
    await db.execute(update(Pedido).where(Pedido.numero == 1).values(status="recebido"))
    await db.commit()
    r3 = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
    assert r3.json()["pedido"]["status"] == "recebido"


async def test_loja_fechada_recusa_pedido(client: AsyncClient, db):
    _, mesa, _, refri, _ = await _cenario(db)
    loja = await db.get(Loja, mesa.loja_id)
    inicio = (datetime.now(UTC) + timedelta(hours=3)).astimezone(
        __import__("zoneinfo").ZoneInfo(loja.fuso)
    )
    loja.config = {
        **loja.config,
        "horario_funcionamento": {
            "inicio": inicio.strftime("%H:%M"),
            "fim": (inicio + timedelta(minutes=30)).strftime("%H:%M"),
        },
    }
    await db.commit()
    c = (await client.get(_url(mesa))).json()
    assert c["loja"]["aberta"] is False
    assert c["sessao"] is None  # loja fechada: ler o QR não ocupa a mesa
    r = await client.post(
        _url(mesa, "/pedidos"), json={"itens": [{"produto_id": str(refri.id)}]}, headers=chave()
    )
    assert r.status_code == 409 and r.json()["erro"] == "loja_fechada"


async def test_rate_limit_por_ponto(client: AsyncClient, db):
    _, mesa, _, refri, _ = await _cenario(db)
    corpo = {"itens": [{"produto_id": str(refri.id)}]}
    for _ in range(10):
        assert (
            await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
        ).status_code == 201
    r = await client.post(_url(mesa, "/pedidos"), json=corpo, headers=chave())
    assert r.status_code == 429


async def test_snapshot_sobrevive_a_mudanca_de_preco(client: AsyncClient, db):
    _, mesa, burger, _, op = await _cenario(db)
    r = await client.post(
        _url(mesa, "/pedidos"),
        json={"itens": [_burger(burger, op, "Mal passado", "Bacon")]},
        headers=chave(),
    )
    await db.execute(update(Produto).values(preco=Decimal("99.00")))
    await db.execute(update(OpcaoAdicional).values(nome="Renomeado"))
    await db.commit()
    s = (await client.get(_url(mesa, "/sessao"))).json()
    item = s["pedidos"][0]["itens"][0]
    assert (item["preco_unitario"], item["total"]) == ("20.00", "24.00")
    assert item["adicionais"][1]["nome"] == "Bacon"
    assert r.json()["pedido"]["id"] == s["pedidos"][0]["id"]
    # Excluir o produto não apaga o item do pedido.
    await db.execute(PedidoItem.__table__.select())
    await db.delete(await db.get(Produto, burger.id))
    await db.commit()
    s = (await client.get(_url(mesa, "/sessao"))).json()
    assert s["pedidos"][0]["itens"][0]["produto_id"] is None
    assert s["total"] == "26.40"
