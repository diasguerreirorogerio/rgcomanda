import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import RefreshToken
from app.perfis import NIVEL, PERFIS, no_minimo, pode_gerenciar
from tests.fabrica import criar_loja, criar_usuario, logar


def test_hierarquia_de_perfis():
    assert set(NIVEL) == set(PERFIS)
    assert no_minimo("atendente") == ("dono", "gerente", "caixa", "atendente")
    assert no_minimo("gerente") == ("dono", "gerente")


@pytest.mark.parametrize(
    ("ator", "alvo", "pode"),
    [
        ("dono", "dono", True),
        ("dono", "gerente", True),
        ("dono", "cozinha", True),
        ("dono", "superadmin", False),
        ("gerente", "dono", False),
        ("gerente", "gerente", False),
        ("gerente", "caixa", True),
        ("gerente", "atendente", True),
        ("gerente", "cozinha", True),
        ("caixa", "atendente", False),
        ("atendente", "cozinha", False),
        ("superadmin", "caixa", False),
    ],
)
def test_pode_gerenciar(ator: str, alvo: str, pode: bool):
    assert pode_gerenciar(ator, alvo) is pode


@pytest.mark.parametrize("perfil", ["caixa", "atendente", "cozinha"])
async def test_perfis_operacionais_nao_acessam_admin(
    client: AsyncClient, db: AsyncSession, perfil: str
):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja, perfil)
    r = await client.get("/api/admin/usuarios", headers=await logar(client, loja, u))
    assert r.status_code == 403
    assert r.json()["erro"] == "proibido"


async def test_superadmin_nao_usa_rotas_de_loja(client: AsyncClient, db: AsyncSession):
    sa = await criar_usuario(db, None, "superadmin")
    r = await client.get("/api/admin/usuarios", headers=await logar(client, None, sa))
    assert r.status_code == 403


async def test_gerente_so_cria_perfis_operacionais(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    gerente = await criar_usuario(db, loja, "gerente")
    h = await logar(client, loja, gerente)

    def corpo(perfil: str, email: str) -> dict:
        return {"nome": "N", "email": email, "senha": "12345678", "perfil": perfil}

    r = await client.post("/api/admin/usuarios", json=corpo("dono", "a@t.com.br"), headers=h)
    assert r.status_code == 403 and r.json()["erro"] == "perfil_nao_permitido"
    r = await client.post("/api/admin/usuarios", json=corpo("gerente", "b@t.com.br"), headers=h)
    assert r.status_code == 403
    r = await client.post("/api/admin/usuarios", json=corpo("cozinha", "c@t.com.br"), headers=h)
    assert r.status_code == 201

    # E não promove alguém a gerente.
    r = await client.patch(
        f"/api/admin/usuarios/{r.json()['id']}", json={"perfil": "gerente"}, headers=h
    )
    assert r.status_code == 403


async def test_gerente_nao_edita_dono(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    gerente = await criar_usuario(db, loja, "gerente")
    h = await logar(client, loja, gerente)
    r = await client.patch(f"/api/admin/usuarios/{dono.id}", json={"ativo": False}, headers=h)
    assert r.status_code == 403


async def test_dono_cria_e_edita_usuario(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    h = await logar(client, loja, dono)
    r = await client.post(
        "/api/admin/usuarios",
        json={"nome": " Bia ", "email": "BIA@t.com.br", "senha": "12345678", "perfil": "gerente"},
        headers=h,
    )
    assert r.status_code == 201
    novo = r.json()
    assert novo["nome"] == "Bia" and novo["email"] == "bia@t.com.br"
    assert "senha_hash" not in novo

    r = await client.patch(f"/api/admin/usuarios/{novo['id']}", json={"perfil": "caixa"}, headers=h)
    assert r.status_code == 200 and r.json()["perfil"] == "caixa"

    # E-mail duplicado na mesma loja.
    r = await client.post(
        "/api/admin/usuarios",
        json={"nome": "B", "email": "bia@t.com.br", "senha": "12345678", "perfil": "caixa"},
        headers=h,
    )
    assert r.status_code == 409 and r.json()["erro"] == "email_em_uso"


async def test_validacao_de_usuario(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    h = await logar(client, loja, dono)
    for corpo in (
        {"nome": "X", "email": "sem-arroba", "senha": "12345678", "perfil": "caixa"},
        {"nome": "X", "email": "x@t.com.br", "senha": "curta", "perfil": "caixa"},
        {"nome": "X", "email": "x@t.com.br", "senha": "12345678", "perfil": "superadmin"},
    ):
        r = await client.post("/api/admin/usuarios", json=corpo, headers=h)
        assert r.status_code == 422, corpo


async def test_nao_desativa_nem_rebaixa_a_si_mesmo(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    h = await logar(client, loja, dono)
    r = await client.patch(f"/api/admin/usuarios/{dono.id}", json={"ativo": False}, headers=h)
    assert r.status_code == 400 and r.json()["erro"] == "proprio_usuario"
    r = await client.patch(f"/api/admin/usuarios/{dono.id}", json={"perfil": "caixa"}, headers=h)
    assert r.status_code == 400 and r.json()["erro"] == "proprio_perfil"
    # Mudar o próprio nome pode.
    r = await client.patch(f"/api/admin/usuarios/{dono.id}", json={"nome": "Eu"}, headers=h)
    assert r.status_code == 200


async def test_desativar_usuario_derruba_sessoes(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    caixa = await criar_usuario(db, loja, "caixa")
    h_caixa = await logar(client, loja, caixa)
    h_dono = await logar(client, loja, dono)

    r = await client.patch(f"/api/admin/usuarios/{caixa.id}", json={"ativo": False}, headers=h_dono)
    assert r.status_code == 200 and r.json()["ativo"] is False

    tokens = list(await db.scalars(select(RefreshToken).where(RefreshToken.usuario_id == caixa.id)))
    assert tokens and all(t.revogado_em is not None for t in tokens)
    assert (await client.get("/api/auth/me", headers=h_caixa)).status_code == 401
