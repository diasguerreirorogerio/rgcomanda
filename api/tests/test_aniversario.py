"""Cupom de aniversário: data no cadastro da fidelidade, cupom pessoal do mês
(um por ano), aviso no WhatsApp e uso só pelo aniversariante."""

from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Cupom, MensagemWhatsapp
from app.worker import cupons_aniversario
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_ponto,
    criar_produto,
    criar_usuario,
    dono_logado,
    logar,
)

FIDELIDADE = {"ativo": True, "pct": "5.00", "validade_dias": 30, "resgate_minimo": "5.00"}
NIVER = {
    "ativo": True,
    "tipo": "percentual",
    "valor": "15.00",
    "pedido_minimo": "0.00",
    "texto": "Parabéns, {nome}! Cupom {cupom}: {desconto} até {validade}.",
}
ONLINE = {
    "ativo": True,
    "retirada": True,
    "entrega": False,
    "bairros": [],
    "pedido_minimo": "0.00",
    "tempo_retirada_min": 20,
    "tempo_entrega_min": 45,
    "pagamento": "na_entrega",
}


def _hoje(fuso: str = "America/Sao_Paulo") -> date:
    return datetime.now(UTC).astimezone(ZoneInfo(fuso)).date()


def _no_mes(meses: int = 0) -> str:
    h = _hoje()
    mes = (h.month - 1 + meses) % 12 + 1
    return date(1990, mes, 10).isoformat()


async def _cenario(client: AsyncClient, db: AsyncSession, **config):  # type: ignore[no-untyped-def]
    loja, h = await dono_logado(client, db)
    loja.config = {**loja.config, "fechar_conta_paga_auto": False, **config}
    await db.commit()
    r = await client.put("/api/admin/fidelidade", json=FIDELIDADE, headers=h)
    assert r.status_code == 200, r.text
    cat = await criar_categoria(db, loja)
    burger = await criar_produto(db, loja, cat, "Burger", preco=Decimal("40.00"))
    mesa = await criar_ponto(db, loja, "Mesa 01")
    mesa2 = await criar_ponto(db, loja, "Mesa 02")
    return loja, h, burger, mesa, mesa2


async def _pedir(client: AsyncClient, mesa, burger) -> str:  # type: ignore[no-untyped-def]
    corpo = {"itens": [{"produto_id": str(burger.id), "quantidade": "1"}]}
    r = await client.post(f"/api/publico/{mesa.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text
    return r.json()["sessao"]["id"]


async def _entrar(client: AsyncClient, mesa, telefone: str, nome: str, nascimento: str | None):  # type: ignore[no-untyped-def]
    corpo = {"telefone": telefone, "nome": nome, "aceite": True, "nascimento": nascimento}
    r = await client.post(f"/api/publico/{mesa.qr_token}/fidelidade", json=corpo)
    assert r.status_code == 200, r.text


async def test_config_e_cupom_do_mes(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, mesa, mesa2 = await _cenario(client, db, whatsapp={"provedor": "fake"})
    r = await client.get("/api/admin/fidelidade/aniversario", headers=h)
    assert r.json()["ativo"] is False

    await _pedir(client, mesa, burger)
    await _entrar(client, mesa, "62999991111", "Ana Souza", _no_mes(0))
    await _pedir(client, mesa2, burger)
    await _entrar(client, mesa2, "62999992222", "Beto", _no_mes(1))

    r = await client.put(
        "/api/admin/fidelidade/aniversario", json={**NIVER, "valor": "150"}, headers=h
    )
    assert r.status_code == 422
    r = await client.put("/api/admin/fidelidade/aniversario", json=NIVER, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["cupons_gerados"] == 1
    # Rodar de novo (worker ou nova gravação) não gera outro cupom no mesmo ano.
    assert await cupons_aniversario({}) == 0

    cupons = list(await db.scalars(select(Cupom).where(Cupom.loja_id == loja.id)))
    assert len(cupons) == 1
    c = cupons[0]
    assert c.codigo.startswith("NIVER") and c.limite_usos == 1
    assert c.valor == Decimal("15.00") and c.aniversario_ano == _hoje().year
    fim = c.valido_ate.astimezone(ZoneInfo(loja.fuso))
    assert fim.day == 1 and fim.hour == 0 and fim.month != _hoje().month

    msgs = list(await db.scalars(select(MensagemWhatsapp)))
    assert len(msgs) == 1 and msgs[0].motivo == "aniversario"
    assert msgs[0].pedido_id is None and msgs[0].telefone == "5562999991111"
    assert msgs[0].texto.startswith(f"Parabéns, Ana! Cupom {c.codigo}: 15% de desconto até ")

    r = await client.get("/api/admin/whatsapp/mensagens", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()[0]["pedido_id"] is None


async def test_cupom_so_para_o_aniversariante(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, mesa, mesa2 = await _cenario(client, db)
    caixa = await criar_usuario(db, loja, "caixa")
    hc = await logar(client, loja, caixa)
    await client.post("/api/caixa/turnos", json={"valor_abertura": "0"}, headers=hc)
    sid = await _pedir(client, mesa, burger)
    await _entrar(client, mesa, "62999991111", "Ana", _no_mes(0))
    r = await client.put("/api/admin/fidelidade/aniversario", json=NIVER, headers=h)
    assert r.json()["cupons_gerados"] == 1
    codigo = (await db.scalar(select(Cupom.codigo).where(Cupom.loja_id == loja.id))) or ""

    # Outra mesa, sem cliente identificado: não aceita.
    sid2 = await _pedir(client, mesa2, burger)
    r = await client.post(f"/api/caixa/sessoes/{sid2}/cupom", json={"codigo": codigo}, headers=hc)
    assert r.json()["erro"] == "cupom_pessoal"
    # Com outro celular, também não.
    await client.post(
        f"/api/caixa/sessoes/{sid2}/fidelidade", json={"telefone": "62988887777"}, headers=hc
    )
    r = await client.post(f"/api/caixa/sessoes/{sid2}/cupom", json={"codigo": codigo}, headers=hc)
    assert r.json()["erro"] == "cupom_pessoal"

    # Na conta da Ana vale: 15% de 40,00.
    r = await client.post(f"/api/caixa/sessoes/{sid}/cupom", json={"codigo": codigo}, headers=hc)
    assert r.status_code == 200, r.text
    assert r.json()["cupom_desconto"] == "6.00"


async def test_cupom_no_pedido_online_pelo_celular(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, mesa, _ = await _cenario(client, db)
    await _pedir(client, mesa, burger)
    await _entrar(client, mesa, "62999991111", "Ana", _no_mes(0))
    await client.put("/api/admin/fidelidade/aniversario", json=NIVER, headers=h)
    codigo = await db.scalar(select(Cupom.codigo).where(Cupom.loja_id == loja.id))
    r = await client.put("/api/admin/online", json=ONLINE, headers=h)
    assert r.status_code == 200, r.text
    token = (await client.get(f"/api/publico/lojas/{loja.slug}/online")).json()["qr_token"]

    def corpo(telefone: str) -> dict:
        return {
            "itens": [{"produto_id": str(burger.id), "quantidade": "1"}],
            "entrega": {"modalidade": "retirada", "nome": "Ana", "telefone": telefone},
            "cupom": codigo,
        }

    r = await client.post(
        f"/api/publico/{token}/pedidos", json=corpo("62977776666"), headers=chave()
    )
    assert r.json()["erro"] == "cupom_pessoal"
    r = await client.post(
        f"/api/publico/{token}/pedidos", json=corpo("(62) 99999-1111"), headers=chave()
    )
    assert r.status_code == 201, r.text
    assert r.json()["sessao"]["cupom_desconto"] == "6.00"


async def test_data_no_cadastro(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, burger, mesa, _ = await _cenario(client, db)
    await _pedir(client, mesa, burger)
    corpo = {"telefone": "62999991111", "aceite": True, "nascimento": "2999-01-01"}
    r = await client.post(f"/api/publico/{mesa.qr_token}/fidelidade", json=corpo)
    assert r.json()["erro"] == "validacao"
    await _entrar(client, mesa, "62999991111", "Ana", "1990-05-20")
    # Uma nova entrada não troca a data já gravada.
    await _entrar(client, mesa, "62999991111", "Ana", "1991-06-21")
    clientes = (await client.get("/api/admin/fidelidade/clientes", headers=h)).json()
    assert clientes[0]["nascimento"] == "1990-05-20"
    r = await client.put(
        f"/api/admin/fidelidade/clientes/{clientes[0]['id']}",
        json={"nome": "Ana  Souza", "nascimento": "1990-06-21"},
        headers=h,
    )
    assert r.json()["nascimento"] == "1990-06-21" and r.json()["nome"] == "Ana Souza"
