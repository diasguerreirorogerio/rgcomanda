"""Estoque com ficha técnica: baixa no pedido, bloqueio sem insumo, estorno no
cancelamento, produto esgotado sozinho e de volta na reposição, movimentos
manuais, estoque baixo e isolamento entre lojas."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    GrupoAdicional,
    MovimentoEstoque,
    OpcaoAdicional,
    Produto,
    ProdutoGrupoAdicional,
)
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_ponto,
    criar_produto,
    criar_usuario,
    dono_logado,
    logar,
)


async def _cenario(client: AsyncClient, db: AsyncSession):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    loja.config = {**loja.config, "taxa_servico_pct": "0"}
    await db.commit()
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("20.00"))
    extras = GrupoAdicional(loja_id=loja.id, nome="Extras", min_escolhas=0, max_escolhas=2)
    db.add(extras)
    await db.flush()
    bacon = OpcaoAdicional(
        loja_id=loja.id, grupo_id=extras.id, nome="Bacon", preco_extra=Decimal("4")
    )
    db.add(bacon)
    db.add(ProdutoGrupoAdicional(loja_id=loja.id, produto_id=burger.id, grupo_id=extras.id))
    await db.commit()
    mesa = await criar_ponto(db, loja)

    async def insumo(nome: str, unidade: str = "un", minimo: str = "0") -> str:
        r = await client.post(
            "/api/admin/estoque/insumos",
            json={"nome": nome, "unidade": unidade, "estoque_minimo": minimo},
            headers=h,
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    pao = await insumo("Pão de hambúrguer", minimo="2")
    carne = await insumo("Carne", "kg")
    fatia = await insumo("Bacon fatia")
    r = await client.put(
        f"/api/admin/estoque/produtos/{burger.id}/ficha",
        json=[{"insumo_id": pao, "quantidade": "1"}, {"insumo_id": carne, "quantidade": "0.150"}],
        headers=h,
    )
    assert r.status_code == 200, r.text
    r = await client.put(
        f"/api/admin/estoque/opcoes/{bacon.id}/ficha",
        json=[{"insumo_id": fatia, "quantidade": "2"}],
        headers=h,
    )
    assert r.status_code == 200
    return loja, h, mesa, burger, bacon, {"pao": pao, "carne": carne, "bacon": fatia}


async def _entrada(client, h, insumo_id, qtd, tipo="entrada", motivo=None):  # type: ignore[no-untyped-def]
    r = await client.post(
        f"/api/admin/estoque/insumos/{insumo_id}/movimentos",
        json={"tipo": tipo, "quantidade": qtd, "motivo": motivo},
        headers=h,
    )
    assert r.status_code == 201, r.text
    return r.json()


async def _pedir(client, mesa, burger, qtd="1", opcoes=()):  # type: ignore[no-untyped-def]
    corpo = {
        "itens": [
            {"produto_id": str(burger.id), "quantidade": qtd, "opcoes": [str(o) for o in opcoes]}
        ]
    }
    return await client.post(f"/api/publico/{mesa.qr_token}/pedidos", json=corpo, headers=chave())


async def _saldos(client, h) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return {
        i["id"]: i["saldo"]
        for i in (await client.get("/api/admin/estoque/insumos", headers=h)).json()
    }


async def test_sem_estoque_produto_esgota_sozinho(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, mesa, burger, _, ins = await _cenario(client, db)
    # Ficha nova com saldo zero: o produto sai do cardápio sozinho.
    await db.refresh(burger)
    assert burger.disponivel is False and burger.esgotado_auto is True
    card = (await client.get(f"/api/publico/{mesa.qr_token}/cardapio")).json()
    prod = card["categorias"][0]["produtos"][0]
    assert prod["disponivel"] is False

    # Reposição: volta sozinho.
    await _entrada(client, h, ins["pao"], "10")
    await _entrada(client, h, ins["carne"], "1.5")
    await db.refresh(burger)
    assert burger.disponivel is True and burger.esgotado_auto is False
    card = (await client.get(f"/api/publico/{mesa.qr_token}/cardapio")).json()
    assert card["categorias"][0]["produtos"][0]["disponivel"] is True


async def test_baixa_estorno_e_bloqueio(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, mesa, burger, bacon, ins = await _cenario(client, db)
    await _entrada(client, h, ins["pao"], "3")
    await _entrada(client, h, ins["carne"], "1")
    await _entrada(client, h, ins["bacon"], "3")

    r = await _pedir(client, mesa, burger, "2")
    assert r.status_code == 201, r.text
    s = await _saldos(client, h)
    assert s[ins["pao"]] == "1" and s[ins["carne"]] == "0.7" and s[ins["bacon"]] == "3"

    # Bacon: 2 fatias por burger; 3 fatias não dão para 2 burgers com bacon.
    r = await _pedir(client, mesa, burger, "1", [bacon.id])
    assert r.status_code == 201
    r = await _pedir(client, mesa, burger, "1", [bacon.id])
    assert r.status_code == 409
    erro = r.json()["detalhes"]["itens"][0]
    assert erro["erro"] in ("sem_estoque", "produto_indisponivel")
    s = await _saldos(client, h)
    assert s[ins["pao"]] == "0" and s[ins["bacon"]] == "1"
    # Acabou o pão: produto esgotado sozinho; bacon com 1 fatia: opção esgotada.
    await db.refresh(burger)
    await db.refresh(bacon)
    assert burger.disponivel is False and bacon.disponivel is False

    # Cancelar o primeiro pedido devolve 2 pães e 0,3 kg de carne (0,55 → 0,85).
    at = await criar_usuario(db, loja, "atendente", email="at@x.com")
    ha = await logar(client, loja, at)
    conta = (await client.get(f"/api/publico/{mesa.qr_token}/sessao")).json()
    primeiro = conta["pedidos"][0]
    item = primeiro["itens"][0]
    r = await client.post(
        f"/api/atendente/itens/{item['id']}/cancelar", json={"motivo": "Desistiu"}, headers=ha
    )
    assert r.status_code == 200, r.text
    s = await _saldos(client, h)
    assert s[ins["pao"]] == "2" and s[ins["carne"]] == "0.85"
    await db.refresh(burger)
    assert burger.disponivel is True

    # Cancelar de novo não devolve duas vezes.
    r = await client.post(
        f"/api/atendente/itens/{item['id']}/cancelar", json={"motivo": "De novo"}, headers=ha
    )
    assert r.status_code == 409
    estornos = list(
        await db.scalars(select(MovimentoEstoque).where(MovimentoEstoque.tipo == "estorno"))
    )
    assert len(estornos) == 2


async def test_quantidade_maior_que_saldo(client: AsyncClient, db: AsyncSession) -> None:
    _, h, mesa, burger, _, ins = await _cenario(client, db)
    await _entrada(client, h, ins["pao"], "2")
    await _entrada(client, h, ins["carne"], "5")
    r = await _pedir(client, mesa, burger, "3")
    assert r.status_code == 409
    e = r.json()["detalhes"]["itens"][0]
    assert e["erro"] == "sem_estoque" and "pão de hambúrguer" in e["mensagem"]
    s = await _saldos(client, h)
    assert s[ins["pao"]] == "2"  # nada foi baixado


async def test_movimentos_manuais_e_historico(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, _, ins = await _cenario(client, db)
    await _entrada(client, h, ins["pao"], "10")
    r = await client.post(
        f"/api/admin/estoque/insumos/{ins['pao']}/movimentos",
        json={"tipo": "perda", "quantidade": "2"},
        headers=h,
    )
    assert r.json()["erro"] == "motivo_obrigatorio"
    d = await _entrada(client, h, ins["pao"], "2", "perda", "Vencido")
    assert d["saldo"] == "8"
    d = await _entrada(client, h, ins["pao"], "1", "contagem")
    assert d["saldo"] == "1" and d["baixo"] is True
    hist = (
        await client.get(f"/api/admin/estoque/movimentos?insumo_id={ins['pao']}", headers=h)
    ).json()
    assert [m["tipo"] for m in hist] == ["contagem", "perda", "entrada"]
    assert hist[0]["quantidade"] == "-7" and hist[1]["motivo"] == "Vencido"

    # Insumo com histórico não é excluído; sem histórico, sim.
    r = await client.delete(f"/api/admin/estoque/insumos/{ins['pao']}", headers=h)
    assert r.json()["erro"] == "insumo_com_historico"
    r = await client.delete(f"/api/admin/estoque/insumos/{ins['bacon']}", headers=h)
    assert r.status_code == 204
    # Nome repetido (sem diferenciar maiúsculas).
    r = await client.post(
        "/api/admin/estoque/insumos", json={"nome": "carne", "unidade": "kg"}, headers=h
    )
    assert r.json()["erro"] == "insumo_duplicado"


async def test_desmarcar_manual_vence_automatico(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, ins = await _cenario(client, db)
    # A loja marca o produto como indisponível à mão: a reposição não religa.
    await client.patch(f"/api/admin/produtos/{burger.id}", json={"disponivel": False}, headers=h)
    await _entrada(client, h, ins["pao"], "5")
    await _entrada(client, h, ins["carne"], "5")
    await db.refresh(burger)
    assert burger.disponivel is False and burger.esgotado_auto is False


async def test_desativar_insumo_libera_produto(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, ins = await _cenario(client, db)
    await client.patch(f"/api/admin/estoque/insumos/{ins['pao']}", json={"ativo": False}, headers=h)
    await client.patch(
        f"/api/admin/estoque/insumos/{ins['carne']}", json={"ativo": False}, headers=h
    )
    await db.refresh(burger)
    assert burger.disponivel is True


async def test_sem_ficha_nao_mexe(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, mesa, _, _, _ = await _cenario(client, db)
    cat = await criar_categoria(db, loja, "Bebidas")
    agua = await criar_produto(db, loja, cat, "Água", preco=Decimal("3"))
    r = await _pedir(client, mesa, agua, "5")
    assert r.status_code == 201
    assert (
        await db.scalar(select(MovimentoEstoque.id).where(MovimentoEstoque.tipo == "baixa"))
    ) is None


async def test_isolamento_e_perfil(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, burger, _, ins = await _cenario(client, db)
    outra, h2 = await dono_logado(client, db)
    assert (await client.get("/api/admin/estoque/insumos", headers=h2)).json() == []
    r = await client.post(
        f"/api/admin/estoque/insumos/{ins['pao']}/movimentos",
        json={"tipo": "entrada", "quantidade": "1"},
        headers=h2,
    )
    assert r.status_code == 404
    r = await client.put(
        f"/api/admin/estoque/produtos/{burger.id}/ficha",
        json=[{"insumo_id": ins["pao"], "quantidade": "1"}],
        headers=h2,
    )
    assert r.status_code == 404
    caixa = await criar_usuario(db, outra, "caixa", email="cx@x.com")
    hc = await logar(client, outra, caixa)
    assert (await client.get("/api/admin/estoque/insumos", headers=hc)).status_code == 403
    p = await db.get(Produto, burger.id)
    assert p is not None
