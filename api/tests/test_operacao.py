"""Operação do dia: esgotado hoje, pausa, tempo de preparo, resumo do dia,
histórico, reajuste, duplicar e planilha do cardápio."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Categoria,
    Evento,
    FichaTecnica,
    GrupoAdicional,
    Insumo,
    Loja,
    OpcaoAdicional,
    Pedido,
    Produto,
    ProdutoGrupoAdicional,
)
from app.services.cardapio_lote import arredondar_preco
from app.services.operacao import proxima_volta
from app.worker import reabrir_produtos
from tests.fabrica import chave, criar_categoria, criar_produto, criar_usuario, dono_logado, logar
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir

D = Decimal


async def _publico(client: AsyncClient, mesa) -> dict:  # type: ignore[no-untyped-def]
    r = await client.get(f"/api/publico/{mesa.qr_token}/cardapio")
    return {p["nome"]: p for c in r.json()["categorias"] for p in c["produtos"]}


# --- Esgotado hoje --------------------------------------------------------------------


def test_volta_as_cinco_da_manha() -> None:
    fuso = "America/Sao_Paulo"  # UTC-3
    noite = datetime(2026, 5, 10, 23, 0, tzinfo=UTC)  # 20:00 locais
    assert proxima_volta(fuso, noite) == datetime(2026, 5, 11, 8, 0, tzinfo=UTC)
    madrugada = datetime(2026, 5, 11, 4, 0, tzinfo=UTC)  # 01:00 locais, ainda "hoje"
    assert proxima_volta(fuso, madrugada) == datetime(2026, 5, 11, 8, 0, tzinfo=UTC)


async def test_cozinha_marca_esgotado_e_volta_sozinho(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client, "cozinha")
    assert (await _publico(client, mesa))["Burger"]["disponivel"] is True

    url = f"/api/painel/produtos/{burger.id}/disponibilidade"
    r = await client.put(url, json={"disponivel": False}, headers=h)
    assert r.status_code == 200 and r.json()["volta_em"]
    # O cache do cardápio foi limpo e o pedido é recusado.
    assert (await _publico(client, mesa))["Burger"]["disponivel"] is False
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/pedidos",
        json={"itens": [{"produto_id": str(burger.id), "quantidade": 1}]},
        headers=chave(),
    )
    assert r.json()["erro"] == "itens_invalidos"

    # "Sem previsão": o worker não mexe.
    r = await client.put(
        f"/api/painel/produtos/{refri.id}/disponibilidade",
        json={"disponivel": False, "so_hoje": False},
        headers=h,
    )
    assert r.json()["volta_em"] is None
    assert await reabrir_produtos({}) == 0  # ainda não chegou a hora
    await db.execute(
        update(Produto)
        .where(Produto.id == burger.id)
        .values(volta_em=datetime.now(UTC) - timedelta(minutes=1))
    )
    await db.commit()
    assert await reabrir_produtos({}) == 1
    cardapio = await _publico(client, mesa)
    assert cardapio["Burger"]["disponivel"] is True and cardapio["Refri"]["disponivel"] is False
    lista = {p["nome"]: p for p in (await client.get("/api/painel/produtos", headers=h)).json()}
    assert lista["Burger"]["volta_em"] is None and lista["Refri"]["disponivel"] is False


async def test_volta_mas_sem_insumo_continua_esgotado(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, _, _, burger, _, _ = await cenario(db, client)
    pao = Insumo(loja_id=loja.id, nome="Pão", unidade="un", saldo=D("0"))
    db.add(pao)
    await db.flush()
    db.add(FichaTecnica(loja_id=loja.id, produto_id=burger.id, insumo_id=pao.id, quantidade=1))
    burger.disponivel = False
    burger.volta_em = datetime.now(UTC) - timedelta(minutes=1)
    await db.commit()
    await reabrir_produtos({})
    await db.refresh(burger)
    assert (burger.disponivel, burger.esgotado_auto, burger.volta_em) == (False, True, None)


async def test_admin_marcar_disponivel_limpa_a_volta(db: AsyncSession, client: AsyncClient) -> None:
    _, h, _, _, burger, _, _ = await cenario(db, client)
    await client.put(
        f"/api/painel/produtos/{burger.id}/disponibilidade", json={"disponivel": False}, headers=h
    )
    r = await client.patch(
        f"/api/admin/produtos/{burger.id}", json={"disponivel": False}, headers=h
    )
    assert r.json()["volta_em"] is None  # o dono decidiu: fica esgotado até mandar voltar


async def test_nao_mexe_em_produto_de_outra_loja(db: AsyncSession, client: AsyncClient) -> None:
    _, _, _, _, burger, _, _ = await cenario(db, client)
    _, h2 = await dono_logado(client, db)
    r = await client.put(
        f"/api/painel/produtos/{burger.id}/disponibilidade", json={"disponivel": False}, headers=h2
    )
    assert r.status_code == 404
    assert (
        await client.post(f"/api/admin/produtos/{burger.id}/duplicar", headers=h2)
    ).status_code == 404
    r = await client.post(
        "/api/admin/produtos/reajuste",
        json={"tipo": "pct", "valor": "50", "aplicar": True},
        headers=h2,
    )
    assert r.json()["mudancas"] == []
    await db.refresh(burger)
    assert burger.disponivel is True and burger.preco == D("20.00")


# --- Pausa ------------------------------------------------------------------------------


async def test_pausa_segura_so_o_cliente(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client)
    corpo = {"itens": [{"produto_id": str(burger.id), "quantidade": 1}]}
    antes = chave()
    url = f"/api/publico/{mesa.qr_token}/pedidos"
    assert (await client.post(url, json=corpo, headers=antes)).status_code == 201

    r = await client.put("/api/painel/pausa", json={"minutos": 20}, headers=h)
    assert r.json()["pausada_ate"]
    assert (await client.get("/api/painel/pedidos", headers=h)).json()["pausada_ate"]
    info = (await client.get(f"/api/publico/{mesa.qr_token}")).json()
    assert info["loja"]["pausada_ate"] and info["loja"]["aberta"] is True
    r = await client.post(url, json=corpo, headers=chave())
    assert r.status_code == 409 and r.json()["erro"] == "pedidos_pausados"
    assert r.json()["detalhes"]["pausada_ate"]
    # Reenvio de um pedido já aceito não vira erro.
    assert (await client.post(url, json=corpo, headers=antes)).status_code == 200
    # O garçom continua lançando.
    r = await client.post(
        f"/api/atendente/pontos/{mesa.id}/pedidos", json=corpo, headers={**h, **chave()}
    )
    assert r.status_code == 201, r.text

    hist = (await client.get("/api/admin/historico", headers=h)).json()["itens"]
    assert [(i["acao"], i["detalhes"]) for i in hist] == [
        ("Pedidos do cliente pausados", "por 20 min")
    ]

    # Salvar as configurações durante a pausa não a desfaz.
    cfg = (await client.get("/api/admin/config", headers=h)).json()
    cfg.pop("pix_ativo")
    assert (await client.put("/api/admin/config", json=cfg, headers=h)).status_code == 200
    assert (await client.get("/api/painel/pausa", headers=h)).json()["pausada_ate"]

    await client.put("/api/painel/pausa", json={"minutos": 0}, headers=h)
    assert (await client.post(url, json=corpo, headers=chave())).status_code == 201
    r = await client.put("/api/painel/pausa", json={"minutos": 999}, headers=h)
    assert r.status_code == 422


async def test_pausa_vencida_nao_vale(db: AsyncSession, client: AsyncClient) -> None:
    _, _, _, _, burger, _, mesa = await cenario(
        db, client, pausa={"ate": (datetime.now(UTC) - timedelta(minutes=1)).isoformat()}
    )
    await pedir(client, mesa, (burger, 1))
    assert (await client.get(f"/api/publico/{mesa.qr_token}")).json()["loja"]["pausada_ate"] is None


# --- Tempo de preparo -------------------------------------------------------------------


async def _pronto(db: AsyncSession, pedido_id: str, minutos: float, ha: timedelta) -> None:
    fim = datetime.now(UTC) - ha
    await db.execute(
        update(Pedido)
        .where(Pedido.id == uuid.UUID(pedido_id))
        .values(status="pronto", criado_em=fim - timedelta(minutes=minutos), pronto_em=fim)
    )
    await db.commit()


async def test_tempo_de_preparo(db: AsyncSession, client: AsyncClient) -> None:
    from app.redis import get_redis

    loja, _, _, _, burger, refri, mesa = await cenario(db, client, mostrar_tempo_preparo=True)

    async def tempo() -> int | None:
        await get_redis().delete(f"rgcomanda:tempo_preparo:{loja.id}")
        r = await client.get(f"/api/publico/{mesa.qr_token}")
        return r.json()["loja"]["tempo_preparo_min"]

    ids = [(await pedir(client, mesa, (burger, 1)))["pedido"]["id"] for _ in range(5)]
    for i in ids[:4]:
        await _pronto(db, i, 12, timedelta(days=2))
    assert await tempo() is None  # quatro pedidos não bastam
    # Só refrigerante não passa pela cozinha: não conta.
    so_refri = (await pedir(client, mesa, (refri, 1)))["pedido"]["id"]
    await _pronto(db, so_refri, 0, timedelta(days=2))
    assert await tempo() is None
    await _pronto(db, ids[4], 80, timedelta(days=2))
    assert await tempo() == 15  # mediana 12 min: um pedido esquecido não estraga

    for i in ids:
        await _pronto(db, i, 200, timedelta(days=1))
    assert await tempo() is None  # ninguém marca "pronto": não promete

    loja_db = await db.get(Loja, loja.id)
    loja_db.config = {**loja_db.config, "mostrar_tempo_preparo": False}
    for i in ids:
        await _pronto(db, i, 10, timedelta(minutes=5))
    assert await tempo() is None


# --- Resumo do dia -----------------------------------------------------------------------


async def test_resumo_do_dia(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(
        db, client, meta_dia="100.00", taxa_servico_pct="0"
    )
    r = (await client.get("/api/admin/hoje", headers=h)).json()
    assert r["vendas"] == "0.00" and r["semana_passada"]["variacao_pct"] is None
    assert r["meta_pct"] == 0

    antigo = await pedir(client, mesa, (burger, 1))
    await db.execute(
        update(Pedido)
        .where(Pedido.id == uuid.UUID(antigo["pedido"]["id"]))
        .values(criado_em=datetime.now(UTC) - timedelta(days=7, seconds=5), status="entregue")
    )
    await db.commit()
    p = await pedir(client, mesa, (burger, 1), (refri, 2))  # 33,00
    r = (await client.get("/api/admin/hoje", headers=h)).json()
    assert r["vendas"] == "33.00" and r["pedidos"] == 1 and r["ticket_pedido"] == "33.00"
    assert r["semana_passada"] == {"vendas": "20.00", "pedidos": 1, "variacao_pct": 65}
    assert r["meta_pct"] == 33 and r["contas_abertas"] == 1 and r["na_cozinha"] == 1
    assert r["valor_em_aberto"] == "53.00" and r["recebido"] == "0.00" and r["atrasados"] == 0

    await abrir_turno(client, h)
    await pagar_e_fechar(client, h, p["sessao"]["id"])
    r = (await client.get("/api/admin/hoje", headers=h)).json()
    assert r["recebido"] == "53.00" and r["contas_abertas"] == 0

    atendente = await criar_usuario(db, loja, "atendente")
    h2 = await logar(client, loja, atendente)
    for rota in ("hoje", "historico", "cardapio.csv"):
        assert (await client.get(f"/api/admin/{rota}", headers=h2)).status_code == 403


# --- Histórico -----------------------------------------------------------------------------


async def test_historico(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, u, _, burger, refri, mesa = await cenario(db, client)
    p = await pedir(client, mesa, (burger, 1), (refri, 1))
    item = p["pedido"]["itens"][0]["id"]
    r = await client.post(
        f"/api/atendente/itens/{item}/cancelar", json={"motivo": "Queimou"}, headers=h
    )
    assert r.status_code == 200, r.text
    await client.patch(f"/api/admin/produtos/{burger.id}", json={"preco": "1234.50"}, headers=h)
    await client.patch(f"/api/admin/produtos/{burger.id}", json={"nome": "Burgão"}, headers=h)
    db.add(
        Evento(
            loja_id=loja.id,
            tipo="fidelidade.identificado",
            dados={"nome": "Maria", "telefone": "62999990000"},
        )
    )
    await db.commit()

    r = (await client.get("/api/admin/historico", headers=h)).json()
    assert [i["tipo"] for i in r["itens"]] == ["produto.preco", "item.cancelado"]
    preco, cancelado = r["itens"]
    assert preco["detalhes"] == "Burger · de R$ 20,00 · para R$ 1.234,50"
    assert preco["usuario"] == u.nome
    assert cancelado["onde"].startswith("Mesa 01 · pedido ")
    assert "motivo Queimou" in cancelado["detalhes"]

    todos = (await client.get("/api/admin/historico?grupo=todos", headers=h)).json()
    assert todos["total"] > 2
    # Nada de dado pessoal do cliente no histórico.
    assert "Maria" not in str(todos) and "62999990000" not in str(todos)
    r = (await client.get("/api/admin/historico?grupo=cardapio", headers=h)).json()
    assert r["total"] == 1
    r = await client.get(f"/api/admin/historico?usuario_id={uuid.uuid4()}&grupo=todos", headers=h)
    assert r.json()["total"] == 0
    r = await client.get("/api/admin/historico.csv", headers=h)
    assert "Item cancelado" in r.text and "Preço alterado" in r.text

    _, h2 = await dono_logado(client, db)
    assert (await client.get("/api/admin/historico?grupo=todos", headers=h2)).json()["total"] == 0


# --- Reajuste --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("valor", "modo", "esperado"),
    [
        ("21.605", "centavo", "21.61"),
        ("21.60", "50c", "21.50"),
        ("21.75", "50c", "22.00"),
        ("21.63", "5c", "21.65"),
        ("21.60", "final90", "21.90"),
        ("21.20", "final90", "20.90"),
        ("0.30", "final90", "0.90"),
        ("21.60", "real", "22.00"),
    ],
)
def test_arredondar_preco(valor: str, modo: str, esperado: str) -> None:
    assert arredondar_preco(D(valor), modo) == D(esperado)


async def test_reajuste_com_previa(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, cat, burger, refri, _ = await cenario(db, client)
    outra = await criar_categoria(db, loja, "Doces")
    pudim = await criar_produto(db, loja, outra, "Pudim", preco=D("10.00"))
    corpo = {"categoria_ids": [str(cat.id)], "tipo": "pct", "valor": "8", "arredondamento": "10c"}
    url = "/api/admin/produtos/reajuste"
    r = (await client.post(url, json=corpo, headers=h)).json()
    assert r["aplicado"] is False
    assert [(m["nome"], m["de"], m["para"]) for m in r["mudancas"]] == [
        ("Burger", "20.00", "21.60"),
        ("Refri", "6.50", "7.00"),
    ]
    await db.refresh(burger)
    assert burger.preco == D("20.00")
    await client.post(url, json={**corpo, "aplicar": True}, headers=h)
    for p, preco in ((burger, "21.60"), (refri, "7.00"), (pudim, "10.00")):
        await db.refresh(p)
        assert p.preco == D(preco)
    eventos = await db.scalars(select(Evento).where(Evento.tipo == "produto.preco"))
    assert len(list(eventos)) == 2

    r = await client.post(url, json={"tipo": "valor", "valor": "-8.00", "aplicar": True}, headers=h)
    assert r.status_code == 422 and "Refri" in r.json()["mensagem"]
    await db.refresh(burger)
    assert burger.preco == D("21.60")  # um problema: nada muda
    assert (
        await client.post(url, json={"tipo": "pct", "valor": "0"}, headers=h)
    ).status_code == 422


# --- Duplicar --------------------------------------------------------------------------------


async def test_duplicar_leva_adicionais_ficha_e_foto(db: AsyncSession, client: AsyncClient) -> None:
    from app.services.armazenamento import get_armazenamento

    loja, h, _, _, burger, refri, _ = await cenario(db, client)
    grupo = GrupoAdicional(loja_id=loja.id, nome="Extras")
    pao = Insumo(loja_id=loja.id, nome="Pão", unidade="un", saldo=D("5"))
    db.add_all([grupo, pao])
    await db.flush()
    db.add_all(
        [
            ProdutoGrupoAdicional(loja_id=loja.id, produto_id=burger.id, grupo_id=grupo.id),
            FichaTecnica(loja_id=loja.id, produto_id=burger.id, insumo_id=pao.id, quantidade=2),
        ]
    )
    arm = get_armazenamento()
    burger.foto_url = await arm.salvar(f"{loja.id}/a-800.webp", b"grande", "image/webp")
    burger.foto_thumb_url = await arm.salvar(f"{loja.id}/a-200.webp", b"thumb", "image/webp")
    burger.codigo = "77"
    await db.commit()
    await client.put(
        f"/api/admin/produtos/{burger.id}/sugestoes", json={"ids": [str(refri.id)]}, headers=h
    )

    r = await client.post(f"/api/admin/produtos/{burger.id}/duplicar", headers=h)
    assert r.status_code == 201, r.text
    c = r.json()
    assert c["nome"] == "Burger (cópia)" and c["disponivel"] is False and c["codigo"] is None
    assert c["grupo_ids"] == [str(grupo.id)] and c["sugestao_ids"] == [str(refri.id)]
    ficha = await db.scalar(
        select(FichaTecnica).where(FichaTecnica.produto_id == uuid.UUID(c["id"]))
    )
    assert ficha.quantidade == 2
    # Apagar o original não leva a foto da cópia.
    assert (await client.delete(f"/api/admin/produtos/{burger.id}", headers=h)).status_code == 204
    assert await arm.ler(c["foto_url"]) == b"grande"


# --- Planilha --------------------------------------------------------------------------------


async def _importar(client: AsyncClient, h: dict, texto: str | bytes, aplicar: bool = False):  # type: ignore[no-untyped-def]
    dados = texto.encode() if isinstance(texto, str) else texto
    return await client.post(
        f"/api/admin/cardapio/importar?aplicar={str(aplicar).lower()}",
        files={"arquivo": ("c.csv", dados, "text/csv")},
        headers=h,
    )


async def test_exportar_e_importar_igual_nao_muda_nada(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, _, cat, *_ = await cenario(db, client)
    await criar_produto(db, loja, cat, "+Queijo", descricao='Com "aspas"; e\nquebra', codigo="001")
    r = await client.get("/api/admin/cardapio.csv", headers=h)
    assert r.status_code == 200 and "20,00" in r.text
    r = (await _importar(client, h, r.content)).json()
    assert (r["criar"], r["atualizar"], r["iguais"], r["erros"]) == (0, 0, 3, [])


async def test_importar_cria_atualiza_e_nao_apaga(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, refri, mesa = await cenario(db, client)
    burger.codigo = "10"
    await db.commit()
    csv = (
        "Categoria;Nome;Preço;Setor;Código;Disponível\r\n"
        "lanches;Burger Especial;R$ 1.022,50;;10;\r\n"  # achado pelo código, muda nome e preço
        "Bebidas;Suco;9,90;nenhum;;não\r\n"
        "BEBIDAS;Água;4;Nenhum;;sim\r\n"
    )
    r = (await _importar(client, h, csv)).json()
    assert r["aplicado"] is False and (r["criar"], r["atualizar"]) == (2, 1)
    assert r["categorias_novas"] == ["Bebidas"]
    assert r["mudancas"][0]["campos"] == ["nome", "preço de 20,00 para 1022,50"]
    assert await db.scalar(select(Categoria).where(Categoria.nome == "Bebidas")) is None

    # Planilha salva pelo Excel antigo (Windows-1252).
    r = await _importar(client, h, csv.encode("cp1252"), aplicar=True)
    assert r.status_code == 200 and r.json()["aplicado"] is True
    await db.refresh(burger)
    assert (burger.nome, burger.preco) == ("Burger Especial", D("1022.50"))
    cardapio = await _publico(client, mesa)
    assert set(cardapio) == {"Burger Especial", "Refri", "Suco", "Água"}
    assert cardapio["Suco"]["disponivel"] is False and cardapio["Água"]["preco"] == "4.00"
    # Mandar de novo não duplica.
    r = (await _importar(client, h, csv, aplicar=True)).json()
    assert (r["criar"], r["atualizar"], r["iguais"]) == (0, 0, 3)


async def test_importar_com_erro_nao_grava_nada(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, *_ = await cenario(db, client)
    csv = (
        "categoria,nome,preco,setor\n"
        "Doces,Pudim,10.00,\n"
        "Doces,Bolo,abc,\n"
        ",Torta,5,\n"
        "Doces,pudim,11,\n"
        "Doces,Brigadeiro,3,forno\n"
        "Doces,Quindim,-3,\n"
    )
    r = (await _importar(client, h, csv, aplicar=True)).json()
    assert r["aplicado"] is False
    assert [e["linha"] for e in r["erros"]] == [3, 4, 5, 6, 7]
    assert "repetido" in r["erros"][2]["mensagem"] and "setor" in r["erros"][3]["mensagem"]
    assert len(list(await db.scalars(select(Produto).where(Produto.loja_id == loja.id)))) == 2

    for ruim in ("", "nome;preco\nA;1\n", "categoria;nome;preco\n", b"PK\x03\x04\x00\x00"):
        assert (await _importar(client, h, ruim)).status_code == 422


async def test_pedido_devolve_opcao_para_pedir_de_novo(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, _, _, _, burger, _, mesa = await cenario(db, client)
    grupo = GrupoAdicional(loja_id=loja.id, nome="Extras")
    db.add(grupo)
    await db.flush()
    bacon = OpcaoAdicional(loja_id=loja.id, grupo_id=grupo.id, nome="Bacon", preco_extra=D("3"))
    db.add_all(
        [bacon, ProdutoGrupoAdicional(loja_id=loja.id, produto_id=burger.id, grupo_id=grupo.id)]
    )
    await db.commit()
    r = await client.post(
        f"/api/publico/{mesa.qr_token}/pedidos",
        json={
            "itens": [{"produto_id": str(burger.id), "quantidade": 1, "opcoes": [str(bacon.id)]}]
        },
        headers=chave(),
    )
    assert r.json()["pedido"]["itens"][0]["adicionais"][0]["opcao_id"] == str(bacon.id)
