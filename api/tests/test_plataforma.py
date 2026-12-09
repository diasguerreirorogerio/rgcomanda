"""Fase 9: plataforma (superadmin) e onboarding de lojas."""

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Categoria, Loja, PontoAtendimento, Produto, Usuario
from tests.fabrica import chave, criar_loja, criar_usuario, logar

NOVA = {
    "nome": "Lanchonete do Zé",
    "slug": "lanchonete-ze",
    "plano": "basico",
    "dono_nome": "José",
    "dono_email": "ZE@Lanchonete.com",
    "dono_senha": "senha-do-ze-123",
    "mesas": 5,
}


async def _super(client: AsyncClient, db: AsyncSession) -> dict[str, str]:
    return await logar(client, None, await criar_usuario(db, None, "superadmin"))


async def test_onboarding_cria_loja_pronta_para_usar(client: AsyncClient, db: AsyncSession) -> None:
    h = await _super(client, db)
    r = await client.post("/api/plataforma/lojas", json=NOVA, headers=h)
    assert r.status_code == 201, r.text
    loja = r.json()
    assert loja["slug"] == "lanchonete-ze" and loja["plano"] == "basico" and loja["ativo"]
    assert loja["dono"] == {"nome": "José", "email": "ze@lanchonete.com"}
    assert loja["uso"]["pontos"] == 6  # 5 mesas + balcão

    lid = loja["id"]
    assert await db.scalar(select(func.count()).where(Categoria.loja_id == lid)) > 0
    assert await db.scalar(select(func.count()).where(Produto.loja_id == lid)) > 0

    # O dono entra e o cliente já consegue pedir pelo QR.
    r = await client.post(
        "/api/auth/login",
        json={"loja": "lanchonete-ze", "email": "ze@lanchonete.com", "senha": "senha-do-ze-123"},
    )
    assert r.status_code == 200
    ponto = await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.loja_id == lid, PontoAtendimento.identificador == "Mesa 01"
        )
    )
    cardapio = (await client.get(f"/api/publico/{ponto.qr_token}/cardapio")).json()
    produto = next(
        p
        for c in cardapio["categorias"]
        if c["disponivel_agora"]
        for p in c["produtos"]
        if p["disponivel"] and not any(g["obrigatorio"] for g in p["grupos"])
    )
    r = await client.post(
        f"/api/publico/{ponto.qr_token}/pedidos",
        json={"itens": [{"produto_id": produto["id"], "quantidade": "1"}]},
        headers=chave(),
    )
    assert r.status_code == 201, r.text
    lista = (await client.get("/api/plataforma/lojas", headers=h)).json()
    assert next(x for x in lista if x["id"] == lid)["uso"]["pedidos_mes"] == 1


async def test_slug_validado_e_unico(client: AsyncClient, db: AsyncSession) -> None:
    h = await _super(client, db)
    await criar_loja(db, slug="ja-existe")
    r = await client.post("/api/plataforma/lojas", json={**NOVA, "slug": "ja-existe"}, headers=h)
    assert r.status_code == 409 and r.json()["erro"] == "slug_em_uso"
    for ruim in ("Com Espaço", "admin", "-x", "a"):
        r = await client.post("/api/plataforma/lojas", json={**NOVA, "slug": ruim}, headers=h)
        assert r.status_code == 422, ruim
    r = await client.post(
        "/api/plataforma/lojas",
        json={**NOVA, "cardapio_exemplo": False, "mesas": 0, "balcao": False},
        headers=h,
    )
    assert r.status_code == 201
    lid = r.json()["id"]
    assert await db.scalar(select(func.count()).where(Categoria.loja_id == lid)) == 0
    assert r.json()["uso"]["pontos"] == 0


async def test_suspender_bloqueia_loja(client: AsyncClient, db: AsyncSession) -> None:
    h = await _super(client, db)
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    hd = await logar(client, loja, dono)
    ponto = PontoAtendimento(
        loja_id=loja.id, tipo="mesa", identificador="Mesa 01", qr_token="q" * 24
    )
    db.add(ponto)
    await db.commit()

    r = await client.patch(
        f"/api/plataforma/lojas/{loja.id}", json={"ativo": False, "plano": "pro"}, headers=h
    )
    assert r.status_code == 200 and r.json()["ativo"] is False and r.json()["plano"] == "pro"
    assert (await client.get("/api/admin/usuarios", headers=hd)).status_code in (401, 403)
    assert (await client.get(f"/api/publico/{'q' * 24}")).status_code == 404
    r = await client.post(
        "/api/auth/login", json={"loja": loja.slug, "email": dono.email, "senha": "senha-forte-123"}
    )
    assert r.status_code in (401, 403)

    await client.patch(f"/api/plataforma/lojas/{loja.id}", json={"ativo": True}, headers=h)
    assert (await client.get(f"/api/publico/{'q' * 24}")).status_code == 200


async def test_so_superadmin(client: AsyncClient, db: AsyncSession) -> None:
    loja = await criar_loja(db)
    hd = await logar(client, loja, await criar_usuario(db, loja, "dono"))
    assert (await client.get("/api/plataforma/lojas", headers=hd)).status_code == 403
    r = await client.post("/api/plataforma/lojas", json=NOVA, headers=hd)
    assert r.status_code == 403
    assert (await client.get("/api/plataforma/lojas")).status_code == 401
    assert await db.scalar(select(func.count()).where(Loja.slug == "lanchonete-ze")) == 0
    assert await db.scalar(select(func.count()).where(Usuario.email == "ze@lanchonete.com")) == 0


async def test_editar_dados_da_loja(client: AsyncClient, db: AsyncSession) -> None:
    h = await _super(client, db)
    loja = await criar_loja(db)
    url = f"/api/plataforma/lojas/{loja.id}"
    r = await client.patch(
        url,
        json={
            "nome": "  Nova Loja ",
            "telefone": "(62) 3333-4444",
            "endereco": "Rua 1",
            "cnpj": "",
        },
        headers=h,
    )
    assert r.status_code == 200
    d = r.json()
    assert (d["nome"], d["telefone"], d["endereco"], d["cnpj"]) == (
        "Nova Loja",
        "(62) 3333-4444",
        "Rua 1",
        None,
    )
    # apagar telefone com texto vazio; nome vazio é recusado
    assert (await client.patch(url, json={"telefone": ""}, headers=h)).json()["telefone"] is None
    assert (await client.patch(url, json={"nome": ""}, headers=h)).status_code == 422
