"""Gorjeta por garçom: a taxa de serviço vai para quem atendeu a mesa."""

from tests.fabrica import chave, criar_usuario, logar
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir


async def _lancar(client, h, mesa, produto, qtd=1):  # type: ignore[no-untyped-def]
    r = await client.post(
        f"/api/atendente/pontos/{mesa.id}/pedidos",
        json={"itens": [{"produto_id": str(produto.id), "quantidade": qtd}]},
        headers={**h, **chave()},
    )
    assert r.status_code == 201, r.text
    return r.json()["sessao"]["id"]


async def test_quem_lanca_primeiro_fica_como_garcom(db, client):  # type: ignore[no-untyped-def]
    loja, h_ger, _, _, burger, _, mesa = await cenario(db, client)
    ana = await criar_usuario(db, loja, "atendente")
    beto = await criar_usuario(db, loja, "atendente")
    h_ana, h_beto = await logar(client, loja, ana), await logar(client, loja, beto)

    sid = await _lancar(client, h_ana, mesa, burger)
    await _lancar(client, h_beto, mesa, burger)
    r = await client.get(f"/api/atendente/sessoes/{sid}", headers=h_beto)
    assert r.json()["garcom"]["id"] == str(ana.id)
    mesas = (await client.get("/api/atendente/mesas", headers=h_beto)).json()
    sessao = next(m for m in mesas if m["id"] == str(mesa.id))["sessoes"][0]
    assert sessao["garcom"]["id"] == str(ana.id)


async def test_confirmar_pedido_do_qr_define_garcom(db, client):  # type: ignore[no-untyped-def]
    loja, h_ger, _, _, burger, _, mesa = await cenario(
        db, client, exigir_confirmacao_primeiro_pedido=True
    )
    ana = await criar_usuario(db, loja, "atendente")
    h_ana = await logar(client, loja, ana)
    criado = await pedir(client, mesa, (burger, 1))
    assert criado["pedido"]["status"] == "aguardando_confirmacao"
    pid = criado["pedido"]["id"]
    r = await client.post(f"/api/atendente/pedidos/{pid}/confirmar", headers=h_ana)
    assert r.status_code == 200, r.text
    assert r.json()["garcom"]["id"] == str(ana.id)


async def test_assumir_e_passar_a_mesa(db, client):  # type: ignore[no-untyped-def]
    loja, h_ger, _, _, burger, _, mesa = await cenario(db, client)
    ana = await criar_usuario(db, loja, "atendente")
    beto = await criar_usuario(db, loja, "atendente")
    cozinha = await criar_usuario(db, loja, "cozinha")
    h_ana, h_beto = await logar(client, loja, ana), await logar(client, loja, beto)
    sid = await _lancar(client, h_ana, mesa, burger)
    url = f"/api/atendente/sessoes/{sid}/garcom"

    # Atendente não passa a mesa de outro para um terceiro, nem solta a mesa alheia.
    r = await client.put(url, json={"usuario_id": str(ana.id)}, headers=h_beto)
    assert r.status_code == 403
    r = await client.put(url, json={"usuario_id": None}, headers=h_beto)
    assert r.status_code == 403
    # Mas pode assumir para si.
    r = await client.put(url, json={"usuario_id": str(beto.id)}, headers=h_beto)
    assert r.status_code == 200
    assert r.json()["garcom"]["id"] == str(beto.id)
    # Gerente passa para qualquer um do salão, menos a cozinha.
    r = await client.put(url, json={"usuario_id": str(cozinha.id)}, headers=h_ger)
    assert r.json()["erro"] == "garcom_invalido"
    r = await client.put(url, json={"usuario_id": str(ana.id)}, headers=h_ger)
    assert r.json()["garcom"]["id"] == str(ana.id)

    r = await client.get("/api/atendente/garcons", headers=h_ana)
    ids = {g["id"] for g in r.json()}
    assert str(cozinha.id) not in ids and {str(ana.id), str(beto.id)} <= ids


async def test_relatorio_de_gorjeta_por_garcom(db, client):  # type: ignore[no-untyped-def]
    loja, h_ger, _, _, burger, refri, mesa = await cenario(db, client)
    ana = await criar_usuario(db, loja, "atendente")
    h_ana = await logar(client, loja, ana)
    await abrir_turno(client, h_ger)

    sid = await _lancar(client, h_ana, mesa, burger, 2)  # 40,00 + 10% = 4,00 de taxa
    await pagar_e_fechar(client, h_ger, sid)
    # Conta pelo QR, sem ninguém da equipe: vai para "Sem garçom".
    criado = await pedir(client, mesa, (refri, 2))  # 13,00 + 1,30
    await pagar_e_fechar(client, h_ger, criado["sessao"]["id"])

    r = await client.get("/api/admin/relatorios", headers=h_ger)
    linhas = {g["garcom"]: g for g in r.json()["garcons"]}
    assert linhas[ana.nome]["taxa_servico"] == "4.00"
    assert linhas[ana.nome]["contas"] == 1
    assert linhas["Sem garçom"]["taxa_servico"] == "1.30"

    r = await client.get("/api/admin/relatorios/garcons.csv", headers=h_ger)
    assert r.status_code == 200
    assert "garcom;contas;consumo;taxa_servico" in r.text
    assert "4,00" in r.text
