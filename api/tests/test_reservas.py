"""Reserva de mesa pelo link da loja e na equipe."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from tests.fabrica import criar_loja, criar_ponto, criar_usuario, logar

SP = ZoneInfo("America/Sao_Paulo")


def _amanha_as(hora: int, minuto: int = 0) -> str:
    dia = (datetime.now(SP) + timedelta(days=1)).date()
    return datetime(dia.year, dia.month, dia.day, hora, minuto, tzinfo=SP).isoformat()


async def _loja_com_reservas(db, client, **config):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    loja.config = {**loja.config, "reservas": {"ativo": True, **config}}
    await db.commit()
    gerente = await criar_usuario(db, loja, "gerente")
    return loja, await logar(client, loja, gerente)


def _pedido(**extra):  # type: ignore[no-untyped-def]
    return {
        "nome": "Ana Souza",
        "telefone": "(62) 99999-1234",
        "pessoas": 4,
        "inicio": _amanha_as(20),
        **extra,
    }


async def test_link_desligado_nao_recebe(db, client):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    r = await client.get(f"/api/publico/lojas/{loja.slug}/reservas")
    assert r.status_code == 404
    assert r.json()["erro"] == "reservas_desligadas"
    r = await client.post(f"/api/publico/lojas/{loja.slug}/reservas", json=_pedido())
    assert r.status_code == 404


async def test_admin_liga_e_cliente_reserva_ve_e_cancela(db, client):  # type: ignore[no-untyped-def]
    loja = await criar_loja(db)
    h = await logar(client, loja, await criar_usuario(db, loja, "dono"))
    r = await client.put(
        "/api/admin/reservas/config", json={"ativo": True, "max_pessoas": 8}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json()["link"].endswith(f"/r/{loja.slug}")

    r = await client.get(f"/api/publico/lojas/{loja.slug}/reservas")
    assert r.status_code == 200
    assert r.json()["max_pessoas"] == 8

    r = await client.post(f"/api/publico/lojas/{loja.slug}/reservas", json=_pedido())
    assert r.status_code == 201, r.text
    criada = r.json()
    assert criada["status"] == "pendente"
    assert criada["telefone"] == "(62) •••••-1234"  # o link não devolve o celular inteiro
    token = criada["token"]

    r = await client.get(f"/api/publico/reservas/{token}")
    assert r.status_code == 200
    assert r.json()["loja"]["slug"] == loja.slug

    r = await client.post(f"/api/publico/reservas/{token}/cancelar")
    assert r.status_code == 200
    assert r.json()["status"] == "cancelada"
    r = await client.post(f"/api/publico/reservas/{token}/cancelar")
    assert r.status_code == 409


async def test_confirmacao_automatica(db, client):  # type: ignore[no-untyped-def]
    loja, _ = await _loja_com_reservas(db, client, confirmacao="automatica")
    r = await client.post(f"/api/publico/lojas/{loja.slug}/reservas", json=_pedido())
    assert r.json()["status"] == "confirmada"


async def test_regras_do_link(db, client):  # type: ignore[no-untyped-def]
    loja, _ = await _loja_com_reservas(db, client, max_pessoas=6, antecedencia_min=120)
    url = f"/api/publico/lojas/{loja.slug}/reservas"

    r = await client.post(url, json=_pedido(pessoas=7))
    assert r.json()["erro"] == "grupo_grande"

    logo = (datetime.now(UTC) + timedelta(minutes=30)).isoformat()
    r = await client.post(url, json=_pedido(inicio=logo))
    assert r.json()["erro"] == "antecedencia"

    longe = (datetime.now(UTC) + timedelta(days=60)).isoformat()
    r = await client.post(url, json=_pedido(inicio=longe))
    assert r.json()["erro"] == "longe_demais"

    r = await client.post(url, json=_pedido(telefone="123456789012"))
    assert r.json()["erro"] == "telefone_invalido"


async def test_fora_do_horario_da_loja(db, client):  # type: ignore[no-untyped-def]
    loja, _ = await _loja_com_reservas(db, client)
    loja.config = {**loja.config, "horario_funcionamento": {"inicio": "18:00", "fim": "23:00"}}
    await db.commit()
    url = f"/api/publico/lojas/{loja.slug}/reservas"
    r = await client.post(url, json=_pedido(inicio=_amanha_as(12)))
    assert r.json()["erro"] == "fora_do_horario"
    r = await client.post(url, json=_pedido(inicio=_amanha_as(19, 30)))
    assert r.status_code == 201


async def test_limite_por_celular(db, client):  # type: ignore[no-untyped-def]
    loja, _ = await _loja_com_reservas(db, client)
    url = f"/api/publico/lojas/{loja.slug}/reservas"
    for hora in (12, 13, 14):
        assert (await client.post(url, json=_pedido(inicio=_amanha_as(hora)))).status_code == 201
    # O limite por IP (5/min) não atrapalha: este é o 4º pedido.
    r = await client.post(url, json=_pedido(inicio=_amanha_as(15)))
    assert r.status_code == 409
    assert r.json()["erro"] == "reservas_demais"


async def test_equipe_escolhe_mesa_e_impede_conflito(db, client):  # type: ignore[no-untyped-def]
    loja, h = await _loja_com_reservas(db, client)
    mesa = await criar_ponto(db, loja, "Mesa 05")
    corpo = _pedido(ponto_id=str(mesa.id), duracao_min=90)
    r = await client.post("/api/atendente/reservas", json=corpo, headers=h)
    assert r.status_code == 201, r.text
    primeira = r.json()
    assert primeira["status"] == "confirmada"
    assert primeira["mesa"] == "Mesa 05"

    # 21:00 começa antes de 20:00 + 90 min: mesma mesa, conflito.
    r = await client.post(
        "/api/atendente/reservas",
        json=_pedido(nome="Bruno", inicio=_amanha_as(21), ponto_id=str(mesa.id)),
        headers=h,
    )
    assert r.status_code == 409
    assert r.json()["erro"] == "mesa_reservada"

    # Às 21:30 a mesa já está livre.
    r = await client.post(
        "/api/atendente/reservas",
        json=_pedido(nome="Bruno", inicio=_amanha_as(21, 30), ponto_id=str(mesa.id)),
        headers=h,
    )
    assert r.status_code == 201

    dia = (datetime.now(SP) + timedelta(days=1)).date().isoformat()
    r = await client.get(f"/api/atendente/reservas?dia={dia}", headers=h)
    assert [x["nome"] for x in r.json()["reservas"]] == ["Ana Souza", "Bruno"]


async def test_status_e_troca_de_mesa(db, client):  # type: ignore[no-untyped-def]
    loja, h = await _loja_com_reservas(db, client)
    m1 = await criar_ponto(db, loja, "Mesa 01")
    m2 = await criar_ponto(db, loja, "Mesa 02")
    balcao = await criar_ponto(db, loja, "Balcão", tipo="balcao")
    r = await client.post(f"/api/publico/lojas/{loja.slug}/reservas", json=_pedido())
    rid = r.json()["id"]
    url = f"/api/atendente/reservas/{rid}"

    r = await client.patch(url, json={"ponto_id": str(balcao.id)}, headers=h)
    assert r.json()["erro"] == "mesa_invalida"
    r = await client.patch(url, json={"status": "confirmada", "ponto_id": str(m1.id)}, headers=h)
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["mesa"]) == ("confirmada", "Mesa 01")
    r = await client.patch(url, json={"ponto_id": str(m2.id)}, headers=h)
    assert r.json()["mesa"] == "Mesa 02"
    r = await client.patch(url, json={"status": "chegou"}, headers=h)
    assert r.json()["status"] == "chegou"
    r = await client.patch(url, json={"status": "cancelada"}, headers=h)
    assert r.status_code == 409
    assert r.json()["erro"] == "transicao_invalida"


async def test_mesa_aparece_reservada_para_o_atendente(db, client):  # type: ignore[no-untyped-def]
    loja, h = await _loja_com_reservas(db, client, aviso_min=60)
    mesa = await criar_ponto(db, loja, "Mesa 07")
    outra = await criar_ponto(db, loja, "Mesa 08")
    daqui_a_pouco = (datetime.now(UTC) + timedelta(minutes=40)).isoformat()
    r = await client.post(
        "/api/atendente/reservas",
        json=_pedido(inicio=daqui_a_pouco, ponto_id=str(mesa.id)),
        headers=h,
    )
    assert r.status_code == 201, r.text
    # Mais tarde não aparece ainda.
    tarde = (datetime.now(UTC) + timedelta(hours=3)).isoformat()
    await client.post(
        "/api/atendente/reservas",
        json=_pedido(nome="Caio", inicio=tarde, ponto_id=str(outra.id)),
        headers=h,
    )
    mesas = {
        m["identificador"]: m for m in (await client.get("/api/atendente/mesas", headers=h)).json()
    }
    assert mesas["Mesa 07"]["situacao"] == "reservada"
    assert mesas["Mesa 07"]["reserva"]["nome"] == "Ana Souza"
    assert mesas["Mesa 08"]["situacao"] == "livre"
    assert mesas["Mesa 08"]["reserva"] is None


async def test_reserva_de_outra_loja_nao_aparece(db, client):  # type: ignore[no-untyped-def]
    loja_a, h_a = await _loja_com_reservas(db, client)
    loja_b, h_b = await _loja_com_reservas(db, client)
    r = await client.post(f"/api/publico/lojas/{loja_a.slug}/reservas", json=_pedido())
    rid = r.json()["id"]
    dia = (datetime.now(SP) + timedelta(days=1)).date().isoformat()
    r = await client.get(f"/api/atendente/reservas?dia={dia}", headers=h_b)
    assert r.json()["reservas"] == []
    r = await client.patch(
        f"/api/atendente/reservas/{rid}", json={"status": "confirmada"}, headers=h_b
    )
    assert r.status_code == 404
    mesa_b = await criar_ponto(db, loja_b, "Mesa B")
    r = await client.patch(
        f"/api/atendente/reservas/{rid}", json={"ponto_id": str(mesa_b.id)}, headers=h_a
    )
    assert r.json()["erro"] == "mesa_invalida"
