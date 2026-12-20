"""Lista de espera: QR da porta, posição, chamada com aviso pelo WhatsApp."""

from datetime import UTC, datetime, timedelta

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FilaEspera, Loja, MensagemWhatsapp
from app.services import fila_espera
from tests.fabrica import criar_loja, criar_ponto, criar_usuario, logar
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir


def _cliente(**extra):  # type: ignore[no-untyped-def]
    return {"nome": "Ana Souza", "telefone": "(62) 99999-1234", "pessoas": 4, **extra}


async def _ligada(db: AsyncSession, client: AsyncClient, **config):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    loja.config = {
        **loja.config,
        "fila_espera": {"ativo": True, **config},
        "whatsapp": {"provedor": "fake"},
    }
    await db.commit()
    h = await logar(client, loja, await criar_usuario(db, loja, "atendente"))
    return loja, h


async def test_fila_desligada_nao_aceita(db: AsyncSession, client: AsyncClient) -> None:
    loja = await criar_loja(db)
    r = await client.get(f"/api/publico/lojas/{loja.slug}/fila")
    assert r.status_code == 404 and r.json()["erro"] == "fila_desligada"
    r = await client.post(f"/api/publico/lojas/{loja.slug}/fila", json=_cliente())
    assert r.status_code == 404


async def test_admin_liga_e_mostra_link_com_qr(db: AsyncSession, client: AsyncClient) -> None:
    loja = await criar_loja(db)
    h = await logar(client, loja, await criar_usuario(db, loja, "gerente"))
    r = await client.put(
        "/api/admin/fila/config", json={"ativo": True, "max_pessoas": 6}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json()["link"].endswith(f"/f/{loja.slug}")
    assert r.json()["qr"].startswith("data:image/png;base64,")
    publico = (await client.get(f"/api/publico/lojas/{loja.slug}/fila")).json()
    assert publico["max_pessoas"] == 6 and publico["aguardando"] == 0


async def test_cliente_entra_ve_posicao_e_desiste(db: AsyncSession, client: AsyncClient) -> None:
    loja, _ = await _ligada(db, client, minutos_por_grupo=10)
    r = await client.post(f"/api/publico/lojas/{loja.slug}/fila", json=_cliente())
    assert r.status_code == 201, r.text
    ana = r.json()
    assert ana["posicao"] == 1 and ana["espera_estimada_min"] == 0
    assert ana["telefone"] == "(62) •••••-1234"
    r = await client.post(
        f"/api/publico/lojas/{loja.slug}/fila",
        json=_cliente(nome="Bia", telefone="62988887777", pessoas=2),
    )
    bia = r.json()
    assert bia["posicao"] == 2 and bia["espera_estimada_min"] == 10

    # O mesmo celular não entra duas vezes.
    r = await client.post(f"/api/publico/lojas/{loja.slug}/fila", json=_cliente(nome="Outra"))
    assert r.status_code == 409 and r.json()["erro"] == "ja_na_fila"

    r = await client.post(f"/api/publico/fila/{ana['token']}/desistir")
    assert r.status_code == 200 and r.json()["status"] == "desistiu"
    r = await client.get(f"/api/publico/fila/{bia['token']}")
    assert r.json()["posicao"] == 1
    r = await client.post(f"/api/publico/fila/{ana['token']}/desistir")
    assert r.status_code == 409


async def test_regras_do_qr(db: AsyncSession, client: AsyncClient) -> None:
    loja, _ = await _ligada(db, client, max_pessoas=4, max_aguardando=1)
    url = f"/api/publico/lojas/{loja.slug}/fila"
    r = await client.post(url, json=_cliente(pessoas=5))
    assert r.json()["erro"] == "grupo_grande"
    r = await client.post(url, json={"nome": "Sem fone", "telefone": "123", "pessoas": 2})
    assert r.status_code == 422
    assert (await client.post(url, json=_cliente())).status_code == 201
    r = await client.post(url, json=_cliente(telefone="62911112222"))
    assert r.json()["erro"] == "fila_cheia"


async def test_equipe_chama_com_mesa_e_avisa_no_whatsapp(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h = await _ligada(db, client)
    mesa = await criar_ponto(db, loja, "Mesa 07")
    r = await client.post(f"/api/publico/lojas/{loja.slug}/fila", json=_cliente())
    token = r.json()["token"]
    # Na porta, a equipe põe um grupo sem celular.
    r = await client.post("/api/atendente/fila", json={"nome": "Carlos", "pessoas": 2}, headers=h)
    assert r.status_code == 201, r.text
    visao = (await client.get("/api/atendente/fila", headers=h)).json()
    assert [f["nome"] for f in visao["fila"]] == ["Ana Souza", "Carlos"]
    assert [m["identificador"] for m in visao["mesas_livres"]] == ["Mesa 07"]
    ana_id = visao["fila"][0]["id"]

    r = await client.patch(
        f"/api/atendente/fila/{ana_id}",
        json={"status": "chamado", "ponto_id": str(mesa.id)},
        headers=h,
    )
    assert r.status_code == 200, r.text
    msgs = list(await db.scalars(select(MensagemWhatsapp)))
    assert len(msgs) == 1 and msgs[0].telefone == "5562999991234"
    assert "Ana" in msgs[0].texto and "(Mesa 07)" in msgs[0].texto
    r = await client.get(f"/api/publico/fila/{token}")
    assert r.json()["status"] == "chamado" and r.json()["mesa"] == "Mesa 07"

    # Chamar de novo reenvia; depois sentou e sai da fila.
    await client.patch(f"/api/atendente/fila/{ana_id}", json={"status": "chamado"}, headers=h)
    assert len(list(await db.scalars(select(MensagemWhatsapp)))) == 2
    r = await client.patch(f"/api/atendente/fila/{ana_id}", json={"status": "sentou"}, headers=h)
    assert [f["nome"] for f in r.json()["fila"]] == ["Carlos"]
    r = await client.patch(f"/api/atendente/fila/{ana_id}", json={"status": "chamado"}, headers=h)
    assert r.status_code == 409


async def test_outra_loja_nao_mexe_na_fila(db: AsyncSession, client: AsyncClient) -> None:
    loja, _ = await _ligada(db, client)
    r = await client.post(f"/api/publico/lojas/{loja.slug}/fila", json=_cliente())
    fid = r.json()["id"]
    outra, h2 = await _ligada(db, client)
    r = await client.patch(f"/api/atendente/fila/{fid}", json={"status": "sentou"}, headers=h2)
    assert r.status_code == 404
    assert (await client.get("/api/atendente/fila", headers=h2)).json()["fila"] == []


async def test_chamado_que_nao_veio_expira(db: AsyncSession, client: AsyncClient) -> None:
    loja, h = await _ligada(db, client, tolerancia_min=10)
    r = await client.post(f"/api/publico/lojas/{loja.slug}/fila", json=_cliente())
    fid = r.json()["id"]
    await client.patch(f"/api/atendente/fila/{fid}", json={"status": "chamado"}, headers=h)
    f = await db.scalar(select(FilaEspera).where(FilaEspera.id == fid))
    f.chamado_em = datetime.now(UTC) - timedelta(minutes=31)
    await db.commit()
    loja = await db.get(Loja, loja.id)
    assert await fila_espera.expirar_chamados(db, loja) == 1
    await db.commit()
    await db.refresh(f)
    assert f.status == "nao_veio"


async def test_mesa_que_fecha_nao_quebra_com_fila(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client, fila_espera={"ativo": True})
    await client.post(f"/api/publico/lojas/{loja.slug}/fila", json=_cliente())
    p = await pedir(client, mesa, (burger, 1))
    await abrir_turno(client, h)
    c = await pagar_e_fechar(client, h, p["sessao"]["id"])
    assert c["status"] == "fechada"
