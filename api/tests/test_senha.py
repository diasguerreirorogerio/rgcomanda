"""Troca de senha pelo próprio usuário e "esqueci minha senha"."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SenhaReset
from app.services import auth as servico_auth
from tests.fabrica import SENHA, criar_loja, criar_usuario, logar

NOVA = "outra-senha-forte"


@pytest.fixture
def emails(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    enviados: list[dict[str, str]] = []

    async def falso(para: str, assunto: str, texto: str) -> bool:
        enviados.append({"para": para, "assunto": assunto, "texto": texto})
        return True

    monkeypatch.setattr(servico_auth, "enviar_email", falso)
    return enviados


def _token(email: dict[str, str]) -> str:
    link = next(p for p in email["texto"].split() if "/redefinir-senha?token=" in p)
    return parse_qs(urlparse(link).query)["token"][0]


async def _login(client: AsyncClient, slug: str, email: str, senha: str) -> int:
    r = await client.post("/api/auth/login", json={"loja": slug, "email": email, "senha": senha})
    return r.status_code


async def test_trocar_senha_derruba_outras_sessoes(client: AsyncClient, db: AsyncSession):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja, "caixa")
    h = await logar(client, loja, u)
    cookie_antigo = client.cookies.get("rgc_refresh")

    r = await client.post(
        "/api/auth/senha", json={"senha_atual": "errada", "nova_senha": NOVA}, headers=h
    )
    assert r.status_code == 400 and r.json()["erro"] == "senha_atual_incorreta"
    r = await client.post(
        "/api/auth/senha", json={"senha_atual": SENHA, "nova_senha": SENHA}, headers=h
    )
    assert r.json()["erro"] == "senha_igual"
    r = await client.post(
        "/api/auth/senha", json={"senha_atual": SENHA, "nova_senha": "curta"}, headers=h
    )
    assert r.status_code == 422

    r = await client.post(
        "/api/auth/senha", json={"senha_atual": SENHA, "nova_senha": NOVA}, headers=h
    )
    assert r.status_code == 200, r.text
    assert r.json()["access_token"]
    assert "set-cookie" in r.headers

    assert await _login(client, loja.slug, u.email, SENHA) == 401
    assert await _login(client, loja.slug, u.email, NOVA) == 200

    # O refresh antigo (de antes da troca) não vale mais.
    assert cookie_antigo
    client.cookies.clear()
    client.cookies.set("rgc_refresh", cookie_antigo, path="/api/auth")
    r = await client.post("/api/auth/refresh")
    assert r.status_code == 401


async def test_trocar_senha_exige_login(client: AsyncClient):
    r = await client.post("/api/auth/senha", json={"senha_atual": SENHA, "nova_senha": NOVA})
    assert r.status_code == 401


async def test_esqueci_e_redefinir(client: AsyncClient, db: AsyncSession, emails):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja, "dono", email="dona@teste.com.br")

    r = await client.post(
        "/api/auth/esqueci", json={"loja": loja.slug, "email": " DONA@teste.com.br"}
    )
    assert r.status_code == 204
    assert len(emails) == 1 and emails[0]["para"] == "dona@teste.com.br"
    token = _token(emails[0])

    r = await client.post("/api/auth/redefinir", json={"token": token, "nova_senha": NOVA})
    assert r.status_code == 204, r.text
    assert await _login(client, loja.slug, u.email, NOVA) == 200
    assert await _login(client, loja.slug, u.email, SENHA) == 401

    # O link só vale uma vez.
    r = await client.post(
        "/api/auth/redefinir", json={"token": token, "nova_senha": "mais-uma-senha"}
    )
    assert r.status_code == 400 and r.json()["erro"] == "link_invalido"


async def test_esqueci_nao_revela_quem_existe(client: AsyncClient, db: AsyncSession, emails):
    loja = await criar_loja(db)
    outra = await criar_loja(db)
    u = await criar_usuario(db, loja)
    inativo = await criar_usuario(db, loja, email="saiu@teste.com.br", ativo=False)

    for corpo in (
        {"loja": loja.slug, "email": "ninguem@teste.com.br"},
        {"loja": "nao-existe", "email": u.email},
        {"loja": outra.slug, "email": u.email},
        {"loja": loja.slug, "email": inativo.email},
        {"email": u.email},  # sem loja: só superadmin
    ):
        r = await client.post("/api/auth/esqueci", json=corpo)
        assert r.status_code == 204
    assert emails == []


async def test_link_vencido_ou_substituido(client: AsyncClient, db: AsyncSession, emails):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    for _ in range(2):
        await client.post("/api/auth/esqueci", json={"loja": loja.slug, "email": u.email})
    primeiro, segundo = _token(emails[0]), _token(emails[1])

    # Pedir de novo invalida o link anterior.
    r = await client.post("/api/auth/redefinir", json={"token": primeiro, "nova_senha": NOVA})
    assert r.json()["erro"] == "link_invalido"

    # Link vencido.
    pedido = (await db.scalars(select(SenhaReset).where(SenhaReset.usado_em.is_(None)))).one()
    pedido.expira_em = datetime.now(UTC) - timedelta(minutes=1)
    await db.commit()
    r = await client.post("/api/auth/redefinir", json={"token": segundo, "nova_senha": NOVA})
    assert r.json()["erro"] == "link_invalido"

    r = await client.post("/api/auth/redefinir", json={"token": "x" * 43, "nova_senha": NOVA})
    assert r.json()["erro"] == "link_invalido"


async def test_esqueci_tem_limite(client: AsyncClient, db: AsyncSession, emails):
    loja = await criar_loja(db)
    u = await criar_usuario(db, loja)
    codigos = [
        (
            await client.post("/api/auth/esqueci", json={"loja": loja.slug, "email": u.email})
        ).status_code
        for _ in range(4)
    ]
    assert codigos[:3] == [204, 204, 204]
    assert codigos[3] == 429


async def test_senha_de_exemplo_recusada_fora_de_dev(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
):
    from app.config import get_settings
    from app.security import SENHA_EXEMPLO

    loja = await criar_loja(db)
    u = await criar_usuario(db, loja, senha=SENHA_EXEMPLO)
    r = await client.post(
        "/api/auth/login", json={"loja": loja.slug, "email": u.email, "senha": SENHA_EXEMPLO}
    )
    assert r.status_code == 403 and r.json()["erro"] == "senha_padrao"

    monkeypatch.setattr(get_settings(), "app_env", "dev")
    assert await _login(client, loja.slug, u.email, SENHA_EXEMPLO) == 200


async def test_cli_proteger_exemplo_e_nova_senha(client: AsyncClient, db: AsyncSession):
    from app import cli
    from app.security import SENHA_EXEMPLO

    exemplo = await criar_loja(db, slug=cli.SLUG_EXEMPLO)
    a = await criar_usuario(db, exemplo, "dono", email="dono@paoquente.dev.br", senha=SENHA_EXEMPLO)
    b = await criar_usuario(db, exemplo, "caixa", email="caixa@paoquente.dev.br")

    async with cli.SessionLocal() as s:
        trocadas = await cli.proteger_exemplo(s)
    assert [e for e, _ in trocadas] == [a.email]  # quem já tinha senha própria fica igual
    assert await _login(client, exemplo.slug, a.email, trocadas[0][1]) == 200
    assert await _login(client, exemplo.slug, b.email, SENHA) == 200

    async with cli.SessionLocal() as s:
        assert await cli.proteger_exemplo(s) == []
        senha = await cli.nova_senha(s, exemplo.slug, " CAIXA@paoquente.dev.br ")
        assert await cli.nova_senha(s, exemplo.slug, "ninguem@x.com") is None
    assert senha and await _login(client, exemplo.slug, b.email, senha) == 200
    assert await _login(client, exemplo.slug, b.email, SENHA) == 401
