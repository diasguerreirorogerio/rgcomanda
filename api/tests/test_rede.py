"""Filiais: rede de lojas com relatório somado."""

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.fabrica import criar_loja, criar_usuario, logar
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir


async def _venda(client, h, mesa, *itens) -> None:  # type: ignore[no-untyped-def]
    criado = await pedir(client, mesa, *itens)
    await pagar_e_fechar(client, h, criado["sessao"]["id"])


async def test_rede_relatorio_somado_e_troca_de_loja(db: AsyncSession, client: AsyncClient) -> None:
    a, ha, ua, _, burger_a, _, mesa_a = await cenario(db, client, perfil="dono")
    b, hb, ub, _, burger_b, refri_b, mesa_b = await cenario(db, client, perfil="dono")
    fora = await criar_loja(db)
    # O mesmo dono tem acesso às duas lojas (mesmo e-mail).
    ub.email = ua.email
    await db.commit()

    sa = await criar_usuario(db, None, "superadmin")
    hs = await logar(client, None, sa)

    r = await client.get("/api/admin/rede", headers=ha)
    assert r.status_code == 404 and r.json()["erro"] == "sem_rede"
    r = await client.post("/api/plataforma/redes", json={"nome": "Rede Teste"}, headers=hs)
    assert r.status_code == 201, r.text
    rede = r.json()["id"]
    r = await client.post("/api/plataforma/redes", json={"nome": "Não pode"}, headers=ha)
    assert r.status_code == 403
    r = await client.put(
        f"/api/plataforma/redes/{rede}/lojas", json={"lojas": [str(a.id), str(b.id)]}, headers=hs
    )
    assert r.status_code == 200, r.text
    assert len(r.json()["lojas"]) == 2

    await abrir_turno(client, ha)
    await abrir_turno(client, hb)
    await _venda(client, ha, mesa_a, (burger_a, "1"))
    await _venda(client, hb, mesa_b, (burger_b, "2"), (refri_b, "2"))

    r = await client.get("/api/admin/rede/relatorio", headers=ha)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["rede"]["nome"] == "Rede Teste"
    assert d["total"]["contas_fechadas"] == 2
    assert d["total"]["pedidos"] == 2
    vendas = {x["loja"]["id"]: x["vendas"] for x in d["lojas"]}
    assert vendas[str(b.id)] == "53.00"
    assert d["total"]["vendas"] == "73.00"
    assert d["total"]["pagamentos"][0]["quantidade"] == 2

    # Gerente não vê a rede.
    g = await criar_usuario(db, a, "gerente")
    hg = await logar(client, a, g)
    r = await client.get("/api/admin/rede/relatorio", headers=hg)
    assert r.status_code == 403

    # Trocar de loja sem senha: só dentro da rede.
    r = await client.post(f"/api/admin/rede/entrar/{b.id}", headers=ha)
    assert r.status_code == 200, r.text
    hb2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    me = (await client.get("/api/auth/me", headers=hb2)).json()
    assert me["loja_id"] == str(b.id)
    r = await client.post(f"/api/admin/rede/entrar/{fora.id}", headers=ha)
    assert r.status_code == 404

    # Tirar a loja B da rede.
    r = await client.put(
        f"/api/plataforma/redes/{rede}/lojas", json={"lojas": [str(a.id)]}, headers=hs
    )
    assert [x["id"] for x in r.json()["lojas"]] == [str(a.id)]
    r = await client.get("/api/admin/rede/relatorio", headers=ha)
    assert len(r.json()["lojas"]) == 1
