from datetime import UTC, datetime, timedelta

import jwt
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import RefreshToken, Usuario
from app.redis import get_redis
from app.routers.auth import COOKIE_REFRESH
from tests.fabrica import SENHA, criar_loja, criar_usuario, logar


async def test_login_devolve_token_e_cookie_httponly(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono", email="Dono@Teste.com.br")

    r = await client.post(
        "/api/auth/login", json={"loja": loja.slug, "email": "dono@teste.com.br", "senha": SENHA}
    )
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["token_type"] == "bearer"
    assert corpo["usuario"]["perfil"] == "dono"
    assert corpo["usuario"]["loja"]["slug"] == loja.slug

    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE_REFRESH}=")
    assert "HttpOnly" in cookie
    assert "Path=/api/auth" in cookie
    assert "SameSite=strict" in cookie

    await db.refresh(dono)
    assert dono.ultimo_login is not None


async def test_email_cadastrado_em_maiusculas_e_normalizado(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja, email="ana@teste.com.br")
    r = await client.post(
        "/api/auth/login", json={"loja": loja.slug, "email": " ANA@teste.com.br ", "senha": SENHA}
    )
    assert r.status_code == 200
    assert r.json()["usuario"]["id"] == str(u.id)


async def test_login_com_credenciais_erradas(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    outra = await criar_loja(db)
    u = await criar_usuario(db, loja)

    casos = [
        {"loja": loja.slug, "email": u.email, "senha": "errada"},
        {"loja": loja.slug, "email": "ninguem@teste.com.br", "senha": SENHA},
        {"loja": "inexistente", "email": u.email, "senha": SENHA},
        # Usuário existe, mas em outra loja.
        {"loja": outra.slug, "email": u.email, "senha": SENHA},
        # Sem loja: só superadmin.
        {"email": u.email, "senha": SENHA},
    ]
    for corpo in casos:
        r = await client.post("/api/auth/login", json=corpo)
        assert r.status_code == 401, corpo
        assert r.json()["erro"] == "credenciais_invalidas"
        # Reinicia o rate limit entre os casos.
        await get_redis().flushdb()


async def test_login_usuario_inativo_e_loja_suspensa(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    inativo = await criar_usuario(db, loja, ativo=False)
    r = await client.post(
        "/api/auth/login", json={"loja": loja.slug, "email": inativo.email, "senha": SENHA}
    )
    assert r.status_code == 401

    suspensa = await criar_loja(db, ativo=False)
    u = await criar_usuario(db, suspensa)
    r = await client.post(
        "/api/auth/login", json={"loja": suspensa.slug, "email": u.email, "senha": SENHA}
    )
    assert r.status_code == 403
    assert r.json()["erro"] == "loja_suspensa"


async def test_login_superadmin_sem_loja(client: AsyncClient, db: AsyncSession):
    sa = await criar_usuario(db, None, "superadmin")
    headers = await logar(client, None, sa)
    r = await client.get("/api/auth/me", headers=headers)
    assert r.status_code == 200
    assert r.json()["perfil"] == "superadmin"
    assert r.json()["loja_id"] is None


async def test_me_exige_token_valido(client: AsyncClient, db: AsyncSession):
    assert (await client.get("/api/auth/me")).status_code == 401
    r = await client.get("/api/auth/me", headers={"Authorization": "Bearer lixo"})
    assert r.status_code == 401
    assert r.json()["erro"] == "nao_autenticado"

    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    vencido = jwt.encode(
        {
            "sub": str(u.id),
            "loja": str(loja.id),
            "perfil": "dono",
            "typ": "access",
            "exp": datetime.now(UTC) - timedelta(minutes=1),
        },
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    r = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {vencido}"})
    assert r.status_code == 401

    forjado = jwt.encode(
        {
            "sub": str(u.id),
            "loja": str(loja.id),
            "perfil": "dono",
            "typ": "access",
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        "outro-segredo-com-tamanho-suficiente-para-hs256",
        algorithm="HS256",
    )
    r = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {forjado}"})
    assert r.status_code == 401


async def test_token_de_usuario_desativado_deixa_de_valer(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    headers = await logar(client, loja, u)
    assert (await client.get("/api/auth/me", headers=headers)).status_code == 200

    u.ativo = False
    await db.commit()
    assert (await client.get("/api/auth/me", headers=headers)).status_code == 401


async def test_token_de_loja_suspensa_deixa_de_valer(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    headers = await logar(client, loja, u)
    loja.ativo = False
    await db.commit()
    r = await client.get("/api/auth/me", headers=headers)
    assert r.status_code == 403
    assert r.json()["erro"] == "loja_suspensa"


async def test_refresh_rotativo(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    await logar(client, loja, u)
    primeiro = client.cookies[COOKIE_REFRESH]

    r = await client.post("/api/auth/refresh")
    assert r.status_code == 200, r.text
    assert r.json()["usuario"]["id"] == str(u.id)
    segundo = client.cookies[COOKIE_REFRESH]
    assert segundo != primeiro

    r = await client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {r.json()['access_token']}"}
    )
    assert r.status_code == 200


async def test_reuso_de_refresh_revoga_a_familia(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    await logar(client, loja, u)
    roubado = client.cookies[COOKIE_REFRESH]

    assert (await client.post("/api/auth/refresh")).status_code == 200
    legitimo = client.cookies[COOKIE_REFRESH]

    # Atacante usa o token antigo: rejeitado e a família inteira cai.
    client.cookies.clear()
    client.cookies.set(COOKIE_REFRESH, roubado)
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401
    assert r.json()["erro"] == "sessao_expirada"
    assert 'rgc_refresh=""' in r.headers["set-cookie"] or "Max-Age=0" in r.headers["set-cookie"]

    client.cookies.clear()
    client.cookies.set(COOKIE_REFRESH, legitimo)
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401

    tokens = list(await db.scalars(select(RefreshToken).where(RefreshToken.usuario_id == u.id)))
    assert tokens and all(t.revogado_em is not None for t in tokens)


async def test_refresh_sem_cookie_ou_expirado(client: AsyncClient, db: AsyncSession):
    assert (await client.post("/api/auth/refresh")).status_code == 401

    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    await logar(client, loja, u)
    token = await db.scalar(select(RefreshToken).where(RefreshToken.usuario_id == u.id))
    token.expira_em = datetime.now(UTC) - timedelta(seconds=1)
    await db.commit()
    assert (await client.post("/api/auth/refresh")).status_code == 401


async def test_refresh_de_usuario_desativado_falha(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    await logar(client, loja, u)
    await db.execute(Usuario.__table__.update().where(Usuario.id == u.id).values(ativo=False))
    await db.commit()
    assert (await client.post("/api/auth/refresh")).status_code == 401


async def test_logout_revoga_refresh(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    await logar(client, loja, u)
    token = client.cookies[COOKIE_REFRESH]

    r = await client.post("/api/auth/logout")
    assert r.status_code == 204
    client.cookies.clear()
    client.cookies.set(COOKIE_REFRESH, token)
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401


async def test_rate_limit_de_login_por_ip(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    corpo = {"loja": loja.slug, "email": u.email, "senha": "errada"}
    for _ in range(5):
        assert (await client.post("/api/auth/login", json=corpo)).status_code == 401
    r = await client.post("/api/auth/login", json=corpo)
    assert r.status_code == 429
    assert r.json()["erro"] == "muitas_requisicoes"
    # Mesmo com a senha certa, continua bloqueado na janela.
    corpo["senha"] = SENHA
    assert (await client.post("/api/auth/login", json=corpo)).status_code == 429
