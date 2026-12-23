"""Vale-presente: compra online por Pix, venda no balcão e uso no caixa."""

from datetime import timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Loja, MovimentoCaixa, ValePresente
from app.services import vales
from app.services.pagamento.fake import FakePixProvider
from tests.fabrica import hoje_na_loja
from tests.util_melhorias import abrir_turno, cenario, conta, pedir

COMPRA = {
    "valor": "100.00",
    "comprador_nome": "Marta Lima",
    "comprador_telefone": "62999990000",
    "presenteado_nome": "João",
    "mensagem": "Feliz aniversário!",
}


async def _loja_com_vales(db, client, pix=None):  # type: ignore[no-untyped-def]
    pix = pix or {"modo": "psp", "psp": "fake"}
    loja, h, u, cat, burger, refri, mesa = await cenario(
        db, client, perfil="dono", pix=pix, taxa_servico_pct="0"
    )
    r = await client.put(
        "/api/admin/vales/config",
        json={"ativo": True, "valores": ["50", "100"], "valor_min": "20", "valor_max": "500"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["link"].endswith(f"/v/{loja.slug}")
    return loja, h, burger, mesa


async def test_compra_online_ativa_pelo_webhook_e_paga_conta(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, burger, mesa = await _loja_com_vales(db, client)
    publico = (await client.get(f"/api/publico/lojas/{loja.slug}/vales")).json()
    assert publico["valores"] == ["50.00", "100.00"]

    r = await client.post(f"/api/publico/lojas/{loja.slug}/vales", json=COMPRA)
    assert r.status_code == 201, r.text
    compra = r.json()
    assert compra["status"] == "pendente" and compra["codigo"] is None
    assert compra["pix"]["copia_cola"] and compra["comprador_telefone"] == "(62) •••••-0000"

    v = await db.scalar(select(ValePresente).where(ValePresente.token == compra["token"]))
    await FakePixProvider({}).simular_pagamento(v.txid)
    r = await client.post(f"/api/webhooks/pix/fake/{loja.slug}", json={"pix": [{"txid": v.txid}]})
    assert r.status_code == 200, r.text
    vale = (await client.get(f"/api/publico/vales/{compra['token']}")).json()
    assert vale["status"] == "ativo" and vale["saldo"] == "100.00"
    codigo = vale["codigo"]
    assert len(codigo) == 14 and codigo.count("-") == 2

    # Conta de R$ 60: o vale paga tudo e sobram R$ 40.
    p = await pedir(client, mesa, (burger, 3))
    sid = p["sessao"]["id"]
    await abrir_turno(client, h)
    r = await client.get(f"/api/caixa/vales/{codigo.lower().replace('-', ' ')}", headers=h)
    assert r.json()["usavel"] is True and r.json()["saldo"] == "100.00"
    r = await client.post(f"/api/caixa/sessoes/{sid}/vale", json={"codigo": codigo}, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["valor"] == "60.00" and r.json()["saldo_restante"] == "40.00"
    c = await conta(client, h, sid)
    assert c["pendente"] == "0.00"
    pag = next(x for x in c["pagamentos"] if x["metodo"] == "vale_presente")
    assert pag["valor"] == "60.00"

    # Estorno do pagamento devolve o saldo ao vale.
    r = await client.post(
        f"/api/caixa/pagamentos/{pag['id']}/estornar", json={"motivo": "lançado errado"}, headers=h
    )
    assert r.status_code == 200, r.text
    r = await client.get(f"/api/caixa/vales/{codigo}", headers=h)
    assert r.json()["saldo"] == "100.00"
    movs = (await client.get(f"/api/admin/vales/{vale['id']}/movimentos", headers=h)).json()
    assert [m["tipo"] for m in movs] == ["ativacao", "uso", "estorno"]


async def test_uso_parcial_limites_e_codigo_errado(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, burger, mesa = await _loja_com_vales(db, client)
    r = await client.post(
        "/api/admin/vales",
        json={"valor": "30.00", "forma_pagamento": "credito", "comprador_nome": "Rui"},
        headers=h,
    )
    assert r.status_code == 201, r.text
    codigo = r.json()["codigo"]
    p = await pedir(client, mesa, (burger, 3))
    sid = p["sessao"]["id"]
    # Sem caixa aberto não usa.
    r = await client.post(f"/api/caixa/sessoes/{sid}/vale", json={"codigo": codigo}, headers=h)
    assert r.json()["erro"] == "turno_fechado"
    await abrir_turno(client, h)
    r = await client.post(
        f"/api/caixa/sessoes/{sid}/vale", json={"codigo": codigo, "valor": "10.00"}, headers=h
    )
    assert r.json()["valor"] == "10.00" and r.json()["saldo_restante"] == "20.00"
    r = await client.post(f"/api/caixa/sessoes/{sid}/vale", json={"codigo": codigo}, headers=h)
    assert r.json()["valor"] == "20.00" and r.json()["saldo_restante"] == "0.00"
    r = await client.post(f"/api/caixa/sessoes/{sid}/vale", json={"codigo": codigo}, headers=h)
    assert r.json()["erro"] == "vale_sem_saldo"
    assert (await conta(client, h, sid))["pendente"] == "30.00"

    r = await client.get("/api/caixa/vales/AAAA-BBBB-CCCC", headers=h)
    assert r.status_code == 404
    r = await client.get("/api/caixa/vales/curto", headers=h)
    assert r.status_code == 422

    # Outra loja não usa o vale desta.
    _, h2, _, _ = await _loja_com_vales(db, client)
    assert (await client.get(f"/api/caixa/vales/{codigo}", headers=h2)).status_code == 404


async def test_pix_estatico_confirmado_pela_loja(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _ = await _loja_com_vales(
        db, client, pix={"modo": "estatico", "chave": "loja@exemplo.com"}
    )
    r = await client.post(f"/api/publico/lojas/{loja.slug}/vales", json=COMPRA)
    compra = r.json()
    assert compra["pix"]["modo"] == "estatico"
    pendentes = (await client.get("/api/admin/vales?status=pendente", headers=h)).json()
    assert [v["id"] for v in pendentes] == [compra["id"]]
    # Webhook não confirma Pix estático.
    v = await db.scalar(select(ValePresente).where(ValePresente.id == compra["id"]))
    assert await vales.processar_txid(db, await db.get(Loja, loja.id), v.txid) == "pendente"
    r = await client.post(f"/api/admin/vales/{compra['id']}/confirmar", headers=h)
    assert r.json()["status"] == "ativo" and r.json()["codigo"]
    r = await client.post(f"/api/admin/vales/{compra['id']}/confirmar", headers=h)
    assert r.json()["erro"] == "vale_ja_pago"


async def test_venda_no_balcao_em_dinheiro_entra_na_gaveta(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, _, _ = await _loja_com_vales(db, client)
    corpo = {"valor": "50.00", "forma_pagamento": "dinheiro", "comprador_nome": "Lia"}
    r = await client.post("/api/admin/vales", json=corpo, headers=h)
    assert r.json()["erro"] == "turno_fechado"
    turno = await abrir_turno(client, h)
    r = await client.post("/api/admin/vales", json=corpo, headers=h)
    assert r.status_code == 201 and r.json()["status"] == "ativo"
    mov = await db.scalar(select(MovimentoCaixa).where(MovimentoCaixa.turno_id == turno["id"]))
    assert mov.tipo == "suprimento" and mov.valor == Decimal("50.00")
    r = await client.post("/api/admin/vales", json={**corpo, "valor": "5.00"}, headers=h)
    assert r.json()["erro"] == "valor_fora_da_faixa"


async def test_cancelar_e_vale_vencido(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, burger, mesa = await _loja_com_vales(db, client)
    r = await client.post(f"/api/publico/lojas/{loja.slug}/vales", json=COMPRA)
    compra = r.json()
    v = await db.scalar(select(ValePresente).where(ValePresente.id == compra["id"]))
    await FakePixProvider({}).simular_pagamento(v.txid)
    await client.get(f"/api/publico/vales/{compra['token']}")  # consulta o PSP
    await db.refresh(v)
    assert v.status == "ativo"
    # Nunca usado e pago por PSP: cancelar devolve o Pix.
    r = await client.post(
        f"/api/admin/vales/{v.id}/cancelar", json={"motivo": "desistiu"}, headers=h
    )
    assert r.json()["status"] == "cancelado" and r.json()["saldo"] == "0.00"
    estado = await FakePixProvider({}).consultar(v.txid)
    assert estado.status == "devolvida"

    r = await client.post(
        "/api/admin/vales",
        json={"valor": "40.00", "forma_pagamento": "pix_balcao", "comprador_nome": "Rui"},
        headers=h,
    )
    outro = await db.scalar(select(ValePresente).where(ValePresente.id == r.json()["id"]))
    outro.validade = hoje_na_loja() - timedelta(days=1)
    await db.commit()
    p = await pedir(client, mesa, (burger, 1))
    await abrir_turno(client, h)
    r = await client.post(
        f"/api/caixa/sessoes/{p['sessao']['id']}/vale", json={"codigo": outro.codigo}, headers=h
    )
    assert r.json()["erro"] == "vale_vencido"
    assert await vales.expirar(db, await db.get(Loja, loja.id)) == 1
    await db.commit()
    await db.refresh(outro)
    assert outro.status == "expirado"


async def test_vales_desligados(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, *_ = await cenario(db, client)
    assert (await client.get(f"/api/publico/lojas/{loja.slug}/vales")).status_code == 404
    r = await client.post(f"/api/publico/lojas/{loja.slug}/vales", json=COMPRA)
    assert r.json()["erro"] == "vales_desligados"
    # Com vales ligados mas sem Pix, o link não vende.
    r = await client.put("/api/admin/vales/config", json={"ativo": True}, headers=h)
    assert r.json()["pix_ativo"] is False
    assert (await client.get(f"/api/publico/lojas/{loja.slug}/vales")).status_code == 404
