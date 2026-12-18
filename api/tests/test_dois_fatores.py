"""Login em duas etapas (TOTP) para dono, gerente e plataforma."""

import time

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import cli
from app.db import SessionLocal
from app.models import Usuario
from app.services import dois_fatores
from tests.fabrica import SENHA, criar_loja, criar_usuario, logar


def test_codigo_totp_bate_com_o_rfc_6238() -> None:
    # Vetor de teste do RFC 6238 (SHA-1, segredo "12345678901234567890").
    segredo = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert dois_fatores.codigo(segredo, 59 // 30) == "287082"
    assert dois_fatores.codigo(segredo, 1111111109 // 30) == "081804"
    agora = 1234567890
    assert dois_fatores.passo_do_codigo(segredo, "005924", agora) == agora // 30
    # Um passo de tolerância para cada lado; dois passos não.
    anterior = dois_fatores.codigo(segredo, agora // 30 - 1)
    assert dois_fatores.passo_do_codigo(segredo, anterior, agora) is not None
    velho = dois_fatores.codigo(segredo, agora // 30 - 3)
    assert dois_fatores.passo_do_codigo(segredo, velho, agora) is None
    assert dois_fatores.passo_do_codigo(segredo, "12345", agora) is None


def _agora(segredo: str, passos: int = 0) -> str:
    return dois_fatores.codigo(segredo, dois_fatores.passo_atual(time.time()) + passos)


async def _ligar(client: AsyncClient, h: dict) -> tuple[str, list[str]]:
    r = await client.post("/api/auth/2fa/iniciar", headers=h)
    assert r.status_code == 200, r.text
    segredo = r.json()["segredo"]
    assert r.json()["uri"].startswith("otpauth://totp/RG%20Comanda%3A")
    assert r.json()["qr"].startswith("data:image/png;base64,")
    r = await client.post("/api/auth/2fa/ativar", json={"codigo": "000000"}, headers=h)
    if _agora(segredo) != "000000":
        assert r.json()["erro"] == "codigo_invalido"
    r = await client.post("/api/auth/2fa/ativar", json={"codigo": _agora(segredo)}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["ativo"] is True and len(r.json()["codigos_recuperacao"]) == 8
    return segredo, r.json()["codigos_recuperacao"]


async def _login(client: AsyncClient, loja, usuario) -> dict:  # type: ignore[no-untyped-def]
    corpo = {"email": usuario.email, "senha": SENHA, "loja": loja.slug if loja else None}
    r = await client.post("/api/auth/login", json=corpo)
    assert r.status_code == 200, r.text
    return r.json()


async def test_ligar_e_entrar_com_codigo(client: AsyncClient, db: AsyncSession) -> None:
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    h = await logar(client, loja, dono)
    assert (await client.get("/api/auth/2fa", headers=h)).json()["ativo"] is False
    segredo, recuperacao = await _ligar(client, h)
    r = await client.post("/api/auth/2fa/iniciar", headers=h)
    assert r.json()["erro"] == "2fa_ja_ativo"

    # Senha certa agora devolve um desafio, sem tokens nem cookie.
    corpo = await _login(client, loja, dono)
    assert corpo["precisa_2fa"] is True and "access_token" not in corpo
    desafio = corpo["desafio"]
    r = await client.post("/api/auth/login/2fa", json={"desafio": desafio, "codigo": "111111"})
    if _agora(segredo) != "111111":
        assert r.json()["erro"] == "codigo_invalido"
    codigo = _agora(segredo)
    r = await client.post("/api/auth/login/2fa", json={"desafio": desafio, "codigo": codigo})
    assert r.status_code == 200, r.text
    assert r.json()["usuario"]["perfil"] == "dono"
    assert "rgc_refresh" in r.headers.get("set-cookie", "")
    # O desafio acabou; e o mesmo código não serve duas vezes.
    r = await client.post("/api/auth/login/2fa", json={"desafio": desafio, "codigo": codigo})
    assert r.json()["erro"] == "desafio_expirado"
    novo = (await _login(client, loja, dono))["desafio"]
    r = await client.post("/api/auth/login/2fa", json={"desafio": novo, "codigo": codigo})
    assert r.json()["erro"] == "codigo_invalido"

    # Código de recuperação vale uma vez.
    r = await client.post(
        "/api/auth/login/2fa", json={"desafio": novo, "codigo": recuperacao[0].upper()}
    )
    assert r.status_code == 200, r.text
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get("/api/auth/2fa", headers=h2)).json()[
        "codigos_recuperacao_restantes"
    ] == 7
    outro = (await _login(client, loja, dono))["desafio"]
    r = await client.post("/api/auth/login/2fa", json={"desafio": outro, "codigo": recuperacao[0]})
    assert r.json()["erro"] == "codigo_invalido"

    # Desligar pede senha e código.
    r = await client.post(
        "/api/auth/2fa/desativar", json={"senha": "errada", "codigo": recuperacao[1]}, headers=h2
    )
    assert r.json()["erro"] == "senha_atual_incorreta"
    r = await client.post(
        "/api/auth/2fa/desativar", json={"senha": SENHA, "codigo": recuperacao[1]}, headers=h2
    )
    assert r.json()["ativo"] is False
    corpo = await _login(client, loja, dono)
    assert "access_token" in corpo


async def test_cinco_erros_encerram_o_desafio(client: AsyncClient, db: AsyncSession) -> None:
    loja = await criar_loja(db)
    gerente = await criar_usuario(db, loja, "gerente")
    segredo, _ = await _ligar(client, await logar(client, loja, gerente))
    desafio = (await _login(client, loja, gerente))["desafio"]
    errado = "999999" if _agora(segredo) != "999999" else "888888"
    for _ in range(5):
        r = await client.post("/api/auth/login/2fa", json={"desafio": desafio, "codigo": errado})
        assert r.json()["erro"] == "codigo_invalido"
    r = await client.post(
        "/api/auth/login/2fa", json={"desafio": desafio, "codigo": _agora(segredo)}
    )
    assert r.json()["erro"] == "desafio_expirado"


async def test_so_para_dono_gerente_e_plataforma(client: AsyncClient, db: AsyncSession) -> None:
    loja = await criar_loja(db)
    caixa = await criar_usuario(db, loja, "caixa")
    h = await logar(client, loja, caixa)
    assert (await client.get("/api/auth/2fa", headers=h)).json()["permitido"] is False
    r = await client.post("/api/auth/2fa/iniciar", headers=h)
    assert r.json()["erro"] == "2fa_nao_permitido"

    admin = await criar_usuario(db, None, "superadmin")
    h = await logar(client, None, admin)
    segredo, _ = await _ligar(client, h)
    corpo = await _login(client, None, admin)
    assert corpo["precisa_2fa"] is True
    r = await client.post(
        "/api/auth/login/2fa", json={"desafio": corpo["desafio"], "codigo": _agora(segredo)}
    )
    assert r.json()["usuario"]["perfil"] == "superadmin"


async def test_dono_desliga_a_do_gerente_e_cli(client: AsyncClient, db: AsyncSession) -> None:
    loja = await criar_loja(db)
    dono = await criar_usuario(db, loja, "dono")
    gerente = await criar_usuario(db, loja, "gerente")
    hd = await logar(client, loja, dono)
    hg = await logar(client, loja, gerente)
    await _ligar(client, hg)
    await _ligar(client, hd)

    r = await client.delete(f"/api/admin/usuarios/{dono.id}/2fa", headers=hg)
    assert r.status_code == 403
    usuarios = (await client.get("/api/admin/usuarios", headers=hd)).json()
    assert {u["email"]: u["totp_ativo"] for u in usuarios}[gerente.email] is True
    r = await client.delete(f"/api/admin/usuarios/{gerente.id}/2fa", headers=hd)
    assert r.status_code == 200 and r.json()["totp_ativo"] is False
    assert "access_token" in await _login(client, loja, gerente)

    # Dono que perdeu tudo: o comando no servidor desliga.
    slug, email, dono_id = loja.slug, dono.email, dono.id
    async with SessionLocal() as sistema:
        assert await cli.desligar_2fa(sistema, slug, email) is True
        assert await cli.desligar_2fa(sistema, slug, "ninguem@x.com") is False
    async with SessionLocal() as sistema:
        u = await sistema.scalar(select(Usuario).where(Usuario.id == dono_id))
        assert u is not None and u.totp_ativo is False and u.totp_segredo is None
