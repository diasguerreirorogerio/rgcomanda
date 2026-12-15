"""Assinatura das lojas: preços, faturas mensais, Pix da plataforma e bloqueio."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Fatura, Loja
from app.services import assinatura
from app.services.pagamento.fake import FakePixProvider
from tests.fabrica import (
    chave,
    criar_categoria,
    criar_loja,
    criar_ponto,
    criar_produto,
    criar_usuario,
    logar,
)

HOJE = date(2026, 12, 15)
COMP = date(2026, 12, 1)


@pytest.fixture
def modo_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "app_env", "dev")


async def _superadmin(client: AsyncClient, db: AsyncSession) -> dict[str, str]:
    u = await criar_usuario(db, None, "superadmin")
    return await logar(client, None, u)


async def _config(client: AsyncClient, h: dict[str, str], **pix) -> dict:  # type: ignore[no-untyped-def]
    corpo = {
        "precos": {"free": "0", "basico": "49.90", "pro": "99.90"},
        "dia_vencimento": 10,
        "tolerancia_dias": 5,
        "pix": {"modo": "psp", "psp": "fake", **pix},
    }
    r = await client.put("/api/plataforma/cobranca", json=corpo, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _loja_antiga(db: AsyncSession, plano: str = "basico", **extra) -> Loja:  # type: ignore[no-untyped-def]
    loja = await criar_loja(db, plano=plano, **extra)
    loja.criado_em = datetime(2026, 10, 5, tzinfo=UTC)
    await db.commit()
    return loja


async def test_so_superadmin_configura_cobranca(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    h = await logar(client, loja, dono)
    assert (await client.get("/api/plataforma/cobranca", headers=h)).status_code == 403
    assert (await client.get("/api/plataforma/faturas", headers=h)).status_code == 403


async def test_config_guarda_credenciais_cifradas(client: AsyncClient, db: AsyncSession):
    h = await _superadmin(client, db)
    corpo = {
        "precos": {"free": "0", "basico": "49.9", "pro": "99.9"},
        "dia_vencimento": 10,
        "tolerancia_dias": 5,
        "pix": {
            "modo": "psp",
            "psp": "efi",
            "chave": "plataforma@exemplo.com.br",
            "credenciais": {"client_id": "id-1", "client_secret": "segredo-1", "sandbox": True},
        },
    }
    r = await client.put("/api/plataforma/cobranca", json=corpo, headers=h)
    assert r.status_code == 200, r.text
    saida = r.json()
    assert saida["precos"]["basico"] == "49.90"
    assert saida["pix"]["credenciais"]["client_secret"] is True
    assert saida["pix"]["url_webhook"].endswith("/api/webhooks/pix-plataforma/efi")
    assert "segredo-1" not in r.text

    cfg = await assinatura.ler_config(db)
    assert "segredo-1" not in str(cfg["pix"]["credenciais"])
    assert assinatura.credenciais(cfg)["client_secret"] == "segredo-1"

    # Salvar de novo sem o segredo mantém o gravado.
    corpo["pix"]["credenciais"] = {"client_id": "id-2"}
    await client.put("/api/plataforma/cobranca", json=corpo, headers=h)
    cred = assinatura.credenciais(await assinatura.ler_config(db))
    assert cred["client_secret"] == "segredo-1" and cred["client_id"] == "id-2"


async def test_gera_fatura_do_mes_so_para_plano_pago(client: AsyncClient, db: AsyncSession):
    h = await _superadmin(client, db)
    await _config(client, h)
    basico = await _loja_antiga(db, "basico")
    pro = await _loja_antiga(db, "pro")
    await _loja_antiga(db, "free")
    nova = await criar_loja(db, plano="basico")  # criada neste mês: não paga
    suspensa = await _loja_antiga(db, "pro")
    suspensa.ativo = False
    await db.commit()

    assert await assinatura.gerar_faturas(db, HOJE) == 2
    assert await assinatura.gerar_faturas(db, HOJE) == 0  # idempotente
    faturas = {f.loja_id: f for f in await db.scalars(select(Fatura))}
    assert set(faturas) == {basico.id, pro.id}
    assert faturas[basico.id].valor == Decimal("49.90")
    assert faturas[pro.id].valor == Decimal("99.90")
    assert faturas[basico.id].competencia == COMP
    assert faturas[basico.id].vencimento == date(2026, 12, 10)
    assert nova.id not in faturas


async def test_atraso_bloqueia_pedidos_pelo_qr_e_pagamento_libera(
    client: AsyncClient, db: AsyncSession, modo_dev
):
    h = await _superadmin(client, db)
    await _config(client, h, chave="plataforma@exemplo.com.br")
    loja = await _loja_antiga(db)
    cat = await criar_categoria(db, loja)
    prod = await criar_produto(db, loja, cat)
    mesa = await criar_ponto(db, loja)
    await assinatura.gerar_faturas(db, HOJE)

    # Dentro da tolerância (vence dia 10, tolerância de 5 dias): ainda libera.
    assert await assinatura.aplicar_bloqueios(db, date(2026, 12, 15)) == {
        "bloqueadas": 0,
        "liberadas": 0,
    }
    assert (await assinatura.aplicar_bloqueios(db, date(2026, 12, 16)))["bloqueadas"] == 1
    await db.refresh(loja)
    assert loja.bloqueio == "inadimplencia"

    r = await client.get(f"/api/publico/{mesa.qr_token}")
    assert r.json()["loja"]["indisponivel"] is True
    assert r.json()["loja"]["aberta"] is False
    corpo = {"itens": [{"produto_id": str(prod.id), "quantidade": "1"}]}
    r = await client.post(f"/api/publico/{mesa.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 409 and r.json()["erro"] == "pedidos_indisponiveis"

    # A equipe continua entrando para pagar.
    dono = await criar_usuario(db, loja, "dono")
    hd = await logar(client, loja, dono)
    r = await client.get("/api/admin/assinatura", headers=hd)
    assert r.status_code == 200
    a = r.json()
    assert a["bloqueada"] is True and a["valor_mensal"] == "49.90"
    fatura = a["faturas"][0]
    assert fatura["status"] == "aberta"

    r = await client.post(f"/api/admin/assinatura/faturas/{fatura['id']}/pix", headers=hd)
    assert r.status_code == 200, r.text
    pix = r.json()
    assert pix["copia_cola"] and pix["qr_base64"] and pix["simulavel"] is True

    # Pedir de novo reaproveita a cobrança ainda válida.
    r2 = await client.post(f"/api/admin/assinatura/faturas/{fatura['id']}/pix", headers=hd)
    assert r2.json()["copia_cola"] == pix["copia_cola"]

    f = await db.get(Fatura, uuid.UUID(fatura["id"]))
    await FakePixProvider().simular_pagamento(f.txid)
    # Webhook da plataforma: só avisa o txid; a confirmação vem da consulta.
    r = await client.post("/api/webhooks/pix-plataforma/fake", json={"pix": [{"txid": f.txid}]})
    assert r.status_code == 200, r.text

    r = await client.get(f"/api/admin/assinatura/faturas/{fatura['id']}", headers=hd)
    assert r.json()["status"] == "paga" and r.json()["copia_cola"] is None
    await db.refresh(loja)
    assert loja.bloqueio is None
    r = await client.post(f"/api/publico/{mesa.qr_token}/pedidos", json=corpo, headers=chave())
    assert r.status_code == 201, r.text


async def test_loja_nao_ve_fatura_de_outra(client: AsyncClient, db: AsyncSession):
    h = await _superadmin(client, db)
    await _config(client, h)
    a = await _loja_antiga(db)
    b = await _loja_antiga(db)
    await assinatura.gerar_faturas(db, HOJE)
    fatura_b = await db.scalar(select(Fatura).where(Fatura.loja_id == b.id))
    dono_a = await criar_usuario(db, a, "dono")
    ha = await logar(client, a, dono_a)
    ids = [
        f["id"] for f in (await client.get("/api/admin/assinatura", headers=ha)).json()["faturas"]
    ]
    assert str(fatura_b.id) not in ids
    for metodo, sufixo in (("get", ""), ("post", "/pix")):
        r = await getattr(client, metodo)(
            f"/api/admin/assinatura/faturas/{fatura_b.id}{sufixo}", headers=ha
        )
        assert r.status_code == 404


async def test_pix_estatico_confirmado_a_mao(client: AsyncClient, db: AsyncSession):
    h = await _superadmin(client, db)
    await _config(client, h, modo="estatico", chave="plataforma@exemplo.com.br", cidade="Goiania")
    loja = await _loja_antiga(db)
    await assinatura.gerar_faturas(db, HOJE)
    await assinatura.aplicar_bloqueios(db, date(2027, 1, 1))
    dono = await criar_usuario(db, loja, "dono")
    hd = await logar(client, loja, dono)
    fatura = (await client.get("/api/admin/assinatura", headers=hd)).json()["faturas"][0]
    r = await client.post(f"/api/admin/assinatura/faturas/{fatura['id']}/pix", headers=hd)
    assert r.json()["modo"] == "estatico" and "plataforma@exemplo.com.br" in r.json()["copia_cola"]

    lista = (await client.get("/api/plataforma/faturas?status=aberta", headers=h)).json()
    assert lista[0]["loja_bloqueada"] is True and lista[0]["vencida"] is True
    r = await client.post(f"/api/plataforma/faturas/{fatura['id']}/pagar", headers=h)
    assert r.status_code == 200 and r.json()["status"] == "paga" and r.json()["pago_manual"]
    await db.refresh(loja)
    assert loja.bloqueio is None
    # Repetir não dá erro.
    assert (
        await client.post(f"/api/plataforma/faturas/{fatura['id']}/pagar", headers=h)
    ).status_code == 200


async def test_cancelar_fatura_libera_loja(client: AsyncClient, db: AsyncSession):
    h = await _superadmin(client, db)
    await _config(client, h)
    loja = await _loja_antiga(db)
    await assinatura.gerar_faturas(db, HOJE)
    await assinatura.aplicar_bloqueios(db, date(2027, 1, 1))
    f = await db.scalar(select(Fatura))
    r = await client.post(f"/api/plataforma/faturas/{f.id}/cancelar", headers=h)
    assert r.json()["status"] == "cancelada"
    await db.refresh(loja)
    assert loja.bloqueio is None


async def test_pix_da_plataforma_desligado(client: AsyncClient, db: AsyncSession):
    h = await _superadmin(client, db)
    await _config(client, h, modo="desligado")
    loja = await _loja_antiga(db)
    await assinatura.gerar_faturas(db, HOJE)
    dono = await criar_usuario(db, loja, "dono")
    hd = await logar(client, loja, dono)
    a = (await client.get("/api/admin/assinatura", headers=hd)).json()
    assert a["pix_disponivel"] is False
    r = await client.post(f"/api/admin/assinatura/faturas/{a['faturas'][0]['id']}/pix", headers=hd)
    assert r.status_code == 409 and r.json()["erro"] == "pix_plataforma_desligado"


async def test_webhook_plataforma_de_outro_psp_e_404(client: AsyncClient, db: AsyncSession):
    h = await _superadmin(client, db)
    await _config(client, h)
    r = await client.post("/api/webhooks/pix-plataforma/efi", json={"pix": []})
    assert r.status_code == 404


async def test_psp_de_teste_recusado_em_producao(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    h = await _superadmin(client, db)
    monkeypatch.setattr(get_settings(), "app_env", "prod")
    corpo = {
        "precos": {"free": "0", "basico": "1", "pro": "2"},
        "dia_vencimento": 10,
        "tolerancia_dias": 5,
        "pix": {"modo": "psp", "psp": "fake"},
    }
    r = await client.put("/api/plataforma/cobranca", json=corpo, headers=h)
    assert r.status_code == 422 and r.json()["erro"] == "psp_de_teste"


async def test_vencimento_limitado_ao_dia_28():
    assert assinatura.vencimento_de(date(2027, 2, 1), 31) == date(2027, 2, 28)
