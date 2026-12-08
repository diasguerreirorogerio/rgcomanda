from datetime import UTC, datetime
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GrupoAdicional, OpcaoAdicional, Produto, ProdutoGrupoAdicional, Sugestao
from app.services.cardapio import aplicar_horario, dentro_do_horario
from app.services.cardapio_exemplo import criar_cardapio_exemplo
from tests.fabrica import criar_categoria, criar_loja, criar_produto, dono_logado


def _url(loja) -> str:  # type: ignore[no-untyped-def]
    return f"/api/publico/lojas/{loja.slug}/cardapio"


async def test_cardapio_publico_sem_login(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    lanches = await criar_categoria(db, loja, "Lanches", ordem=1)
    bebidas = await criar_categoria(db, loja, "Bebidas", ordem=0)
    await criar_categoria(db, loja, "Vazia", ordem=2)
    await criar_categoria(db, loja, "Inativa", ordem=3, ativo=False)
    burger = await criar_produto(
        db, loja, lanches, "Burger", preco=Decimal("25.90"), codigo="B1", destaque=True
    )
    await criar_produto(db, loja, bebidas, "Refri", preco=Decimal("6.50"), disponivel=False)

    g = GrupoAdicional(loja_id=loja.id, nome="Extras", min_escolhas=0, max_escolhas=2)
    db.add(g)
    await db.flush()
    db.add_all(
        [
            OpcaoAdicional(loja_id=loja.id, grupo_id=g.id, nome="Bacon", preco_extra=Decimal("4")),
            OpcaoAdicional(
                loja_id=loja.id, grupo_id=g.id, nome="Esgotado", preco_extra=0, disponivel=False
            ),
            ProdutoGrupoAdicional(loja_id=loja.id, produto_id=burger.id, grupo_id=g.id),
        ]
    )
    await db.commit()

    r = await client.get(_url(loja))
    assert r.status_code == 200
    c = r.json()
    assert c["loja"]["nome"] == loja.nome
    # Só categorias ativas e com produtos, na ordem definida.
    assert [x["nome"] for x in c["categorias"]] == ["Bebidas", "Lanches"]
    (refri,) = c["categorias"][0]["produtos"]
    assert refri["disponivel"] is False  # aparece como esgotado
    (item,) = c["categorias"][1]["produtos"]
    assert item["preco"] == "25.90"
    assert "codigo" not in item and "setor_preparo" not in item  # dados internos fora
    assert item["grupos"][0]["opcoes"] == [
        {"id": item["grupos"][0]["opcoes"][0]["id"], "nome": "Bacon", "preco_extra": "4.00"}
    ]
    assert c["destaques"] == [str(burger.id)]


async def test_loja_inexistente_ou_suspensa(client: AsyncClient, db: AsyncSession):
    assert (await client.get("/api/publico/lojas/nao-existe/cardapio")).status_code == 404
    suspensa = await criar_loja(db, ativo=False)
    r = await client.get(_url(suspensa))
    assert r.status_code == 404 and r.json()["erro"] == "loja_nao_encontrada"


async def test_cache_e_invalidacao_por_escrita_no_admin(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    p = await criar_produto(db, loja, cat, preco=Decimal("10.00"))

    assert (await client.get(_url(loja))).json()["categorias"][0]["produtos"][0]["preco"] == "10.00"

    # Mudança direta no banco (sem passar pela API) não aparece: veio do cache.
    await db.execute(update(Produto).where(Produto.id == p.id).values(preco=Decimal("99.00")))
    await db.commit()
    assert (await client.get(_url(loja))).json()["categorias"][0]["produtos"][0]["preco"] == "10.00"

    # Pela API do admin, o cache é invalidado na hora.
    await client.patch(f"/api/admin/produtos/{p.id}", json={"preco": "12.00"}, headers=h)
    assert (await client.get(_url(loja))).json()["categorias"][0]["produtos"][0]["preco"] == "12.00"


async def test_etag_responde_304_quando_nada_mudou(client: AsyncClient, db: AsyncSession):
    loja, h = await dono_logado(client, db)
    cat = await criar_categoria(db, loja)
    p = await criar_produto(db, loja, cat)

    r1 = await client.get(_url(loja))
    etag = r1.headers["etag"]
    assert r1.headers["cache-control"] == "no-cache"
    r2 = await client.get(_url(loja), headers={"If-None-Match": etag})
    assert r2.status_code == 304 and r2.content == b""

    await client.patch(f"/api/admin/produtos/{p.id}", json={"disponivel": False}, headers=h)
    r3 = await client.get(_url(loja), headers={"If-None-Match": etag})
    assert r3.status_code == 200 and r3.headers["etag"] != etag


async def test_cardapio_funciona_com_redis_fora(client: AsyncClient, db: AsyncSession, monkeypatch):  # type: ignore[no-untyped-def]
    from unittest.mock import AsyncMock, MagicMock

    loja = await criar_loja(db)
    await criar_produto(db, loja, await criar_categoria(db, loja))
    quebrado = MagicMock()
    quebrado.get = AsyncMock(side_effect=ConnectionError)
    quebrado.set = AsyncMock(side_effect=ConnectionError)
    monkeypatch.setattr("app.services.cardapio.get_redis", lambda: quebrado)
    r = await client.get(_url(loja))
    assert r.status_code == 200 and len(r.json()["categorias"]) == 1


async def test_sugestoes_so_de_produtos_visiveis(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    ativa = await criar_categoria(db, loja, "Ativa")
    inativa = await criar_categoria(db, loja, "Inativa", ativo=False)
    a = await criar_produto(db, loja, ativa, "A")
    b = await criar_produto(db, loja, ativa, "B")
    oculto = await criar_produto(db, loja, inativa, "Oculto")
    db.add_all(
        [
            Sugestao(loja_id=loja.id, produto_id=a.id, produto_sugerido_id=oculto.id, ordem=0),
            Sugestao(loja_id=loja.id, produto_id=a.id, produto_sugerido_id=b.id, ordem=1),
        ]
    )
    await db.commit()
    produtos = (await client.get(_url(loja))).json()["categorias"][0]["produtos"]
    assert next(p for p in produtos if p["nome"] == "A")["sugestoes"] == [str(b.id)]


async def test_isolamento_cardapio_publico(client: AsyncClient, db: AsyncSession):
    a = await criar_loja(db)
    b = await criar_loja(db)
    await criar_produto(db, a, await criar_categoria(db, a), "Só da A")
    await criar_produto(db, b, await criar_categoria(db, b), "Só da B")
    nomes = [
        p["nome"] for c in (await client.get(_url(a))).json()["categorias"] for p in c["produtos"]
    ]
    assert nomes == ["Só da A"]


# --- Horário das categorias ------------------------------------------------------------

_SEG_0930 = datetime(2026, 12, 7, 9, 30)  # segunda-feira
_SEG_1100 = datetime(2026, 12, 7, 11, 0)
_SEG_2330 = datetime(2026, 12, 7, 23, 30)
_TER_0130 = datetime(2026, 12, 8, 1, 30)
_TER_0300 = datetime(2026, 12, 8, 3, 0)


@pytest.mark.parametrize(
    ("horario", "agora", "esperado"),
    [
        (None, _SEG_0930, True),
        ({"inicio": "06:00", "fim": "11:00"}, _SEG_0930, True),
        ({"inicio": "06:00", "fim": "11:00"}, _SEG_1100, False),  # fim é exclusivo
        ({"inicio": "06:00", "fim": "11:00", "dias": [5, 6]}, _SEG_0930, False),
        ({"inicio": "06:00", "fim": "11:00", "dias": [0]}, _SEG_0930, True),
        # Atravessando a meia-noite: vale o dia em que a janela começa.
        ({"inicio": "18:00", "fim": "02:00"}, _SEG_2330, True),
        ({"inicio": "18:00", "fim": "02:00"}, _TER_0130, True),
        ({"inicio": "18:00", "fim": "02:00"}, _TER_0300, False),
        ({"inicio": "18:00", "fim": "02:00", "dias": [0]}, _TER_0130, True),
        ({"inicio": "18:00", "fim": "02:00", "dias": [1]}, _TER_0130, False),
    ],
)
def test_dentro_do_horario(horario, agora, esperado):  # type: ignore[no-untyped-def]
    assert dentro_do_horario(horario, agora) is esperado


def test_horario_usa_o_fuso_da_loja():
    estrutura = {
        "loja": {"fuso": "America/Sao_Paulo"},
        "categorias": [
            {
                "id": "c1",
                "nome": "Café da manhã",
                "horario_disponivel": {"inicio": "06:00", "fim": "11:00"},
                "produtos": [{"id": "p1", "destaque": True, "disponivel": True}],
            }
        ],
    }
    # 12:00 UTC = 09:00 em São Paulo: aberto. 15:00 UTC = 12:00: fechado.
    aberto = aplicar_horario(estrutura, datetime(2026, 12, 7, 12, 0, tzinfo=UTC))
    fechado = aplicar_horario(estrutura, datetime(2026, 12, 7, 15, 0, tzinfo=UTC))
    assert aberto["categorias"][0]["disponivel_agora"] is True
    assert aberto["destaques"] == ["p1"]
    assert fechado["categorias"][0]["disponivel_agora"] is False
    assert fechado["destaques"] == []  # fora do horário não vira destaque


async def test_cardapio_exemplo_idempotente(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    assert await criar_cardapio_exemplo(db, loja.id) is True
    await db.commit()
    assert await criar_cardapio_exemplo(db, loja.id) is False
    c = (await client.get(_url(loja))).json()
    assert [x["nome"] for x in c["categorias"]] == ["Café da manhã", "Cafés", "Salgados", "Bebidas"]
    misto = next(p for x in c["categorias"] for p in x["produtos"] if p["nome"] == "Misto quente")
    assert [g["nome"] for g in misto["grupos"]] == ["Tipo de pão", "Extras"]
    assert misto["grupos"][0]["obrigatorio"] is True
    assert len(misto["sugestoes"]) == 2
