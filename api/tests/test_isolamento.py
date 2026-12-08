"""Uma loja não vê nem altera nada de outra (critério de aceite da v1).

Testa as duas barreiras: a API (filtro pelo loja_id do token) e o RLS do
PostgreSQL, que continua bloqueando mesmo se a aplicação esquecer o filtro.
"""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Base, Loja, Usuario
from app.tenancy import ativar_loja
from tests.fabrica import criar_loja, criar_usuario, logar


@pytest.fixture
async def duas_lojas(db: AsyncSession):  # type: ignore[no-untyped-def]
    a = await criar_loja(db, "loja-a")
    b = await criar_loja(db, "loja-b")
    dono_a = await criar_usuario(db, a, "dono")
    dono_b = await criar_usuario(db, b, "dono")
    caixa_b = await criar_usuario(db, b, "caixa")
    return a, b, dono_a, dono_b, caixa_b


# --- Barreira 1: API ---------------------------------------------------------


async def test_api_lista_so_usuarios_da_propria_loja(client: AsyncClient, duas_lojas):  # type: ignore[no-untyped-def]
    a, _, dono_a, dono_b, caixa_b = duas_lojas
    headers = await logar(client, a, dono_a)
    r = await client.get("/api/admin/usuarios", headers=headers)
    assert r.status_code == 200
    ids = {u["id"] for u in r.json()}
    assert ids == {str(dono_a.id)}
    assert str(dono_b.id) not in ids and str(caixa_b.id) not in ids


async def test_api_nao_altera_usuario_de_outra_loja(
    client: AsyncClient, db: AsyncSession, duas_lojas
):  # type: ignore[no-untyped-def]
    a, _, dono_a, _, caixa_b = duas_lojas
    headers = await logar(client, a, dono_a)
    r = await client.patch(
        f"/api/admin/usuarios/{caixa_b.id}",
        json={"nome": "Invadido", "ativo": False},
        headers=headers,
    )
    assert r.status_code == 404
    await db.refresh(caixa_b)
    assert caixa_b.nome != "Invadido"
    assert caixa_b.ativo is True


async def test_api_cria_usuario_sempre_na_loja_do_token(
    client: AsyncClient, db: AsyncSession, duas_lojas
):  # type: ignore[no-untyped-def]
    a, b, dono_a, _, _ = duas_lojas
    headers = await logar(client, a, dono_a)
    r = await client.post(
        "/api/admin/usuarios",
        # loja_id enviado pelo cliente é ignorado.
        json={
            "nome": "Novo",
            "email": "novo@teste.com.br",
            "senha": "12345678",
            "perfil": "caixa",
            "loja_id": str(b.id),
        },
        headers=headers,
    )
    assert r.status_code == 201
    novo = await db.get(Usuario, uuid.UUID(r.json()["id"]))
    assert novo.loja_id == a.id


async def test_mesmo_email_pode_existir_em_lojas_diferentes(client: AsyncClient, duas_lojas):  # type: ignore[no-untyped-def]
    a, _, dono_a, _, caixa_b = duas_lojas
    headers = await logar(client, a, dono_a)
    r = await client.post(
        "/api/admin/usuarios",
        json={"nome": "X", "email": caixa_b.email, "senha": "12345678", "perfil": "caixa"},
        headers=headers,
    )
    assert r.status_code == 201


# --- Barreira 2: RLS no banco ------------------------------------------------


async def test_rls_select_so_enxerga_a_propria_loja(duas_lojas):  # type: ignore[no-untyped-def]
    a, _, dono_a, _, _ = duas_lojas
    async with SessionLocal() as s:
        await ativar_loja(s, a.id)
        # Consulta SEM filtro de loja: o RLS é quem filtra.
        usuarios = list(await s.scalars(select(Usuario)))
        lojas = list(await s.scalars(select(Loja)))
    assert [u.id for u in usuarios] == [dono_a.id]
    assert [loja.id for loja in lojas] == [a.id]


async def test_rls_update_em_outra_loja_nao_afeta_linhas(db: AsyncSession, duas_lojas):  # type: ignore[no-untyped-def]
    a, b, _, _, caixa_b = duas_lojas
    async with SessionLocal() as s:
        await ativar_loja(s, a.id)
        r1 = await s.execute(update(Usuario).where(Usuario.id == caixa_b.id).values(nome="X"))
        r2 = await s.execute(update(Loja).where(Loja.id == b.id).values(nome="X"))
        await s.commit()
    assert r1.rowcount == 0 and r2.rowcount == 0
    await db.refresh(caixa_b)
    assert caixa_b.nome != "X"


async def test_rls_bloqueia_insert_com_loja_alheia(duas_lojas):  # type: ignore[no-untyped-def]
    a, b, _, _, _ = duas_lojas
    async with SessionLocal() as s:
        await ativar_loja(s, a.id)
        s.add(
            Usuario(
                loja_id=b.id, nome="Intruso", email="i@t.com.br", senha_hash="x", perfil="caixa"
            )
        )
        with pytest.raises(DBAPIError, match="row-level security"):
            await s.flush()


async def test_rls_bloqueia_delete_em_outra_loja(db: AsyncSession, duas_lojas):  # type: ignore[no-untyped-def]
    a, _, _, _, caixa_b = duas_lojas
    async with SessionLocal() as s:
        await ativar_loja(s, a.id)
        r = await s.execute(text("DELETE FROM usuario WHERE id = :id"), {"id": caixa_b.id})
        await s.commit()
    assert r.rowcount == 0
    assert await db.get(Usuario, caixa_b.id) is not None


async def test_rls_sem_loja_definida_nao_ve_nada(duas_lojas):  # type: ignore[no-untyped-def]
    async with SessionLocal() as s:
        await s.execute(text("SET LOCAL ROLE rgcomanda_rls"))
        assert (await s.execute(text("SELECT count(*) FROM usuario"))).scalar() == 0
        assert (await s.execute(text("SELECT count(*) FROM loja"))).scalar() == 0


async def test_rls_vale_em_todas_as_transacoes_da_sessao(duas_lojas):  # type: ignore[no-untyped-def]
    a, _, dono_a, _, _ = duas_lojas
    async with SessionLocal() as s:
        await ativar_loja(s, a.id)
        for _ in range(3):
            ids = list(await s.scalars(select(Usuario.id)))
            assert ids == [dono_a.id]
            await s.commit()


async def test_papel_rls_nao_acessa_refresh_tokens():
    async with SessionLocal() as s:
        await ativar_loja(s, uuid.uuid4())
        with pytest.raises(DBAPIError, match="permission denied"):
            await s.execute(text("SELECT 1 FROM refresh_token"))


async def test_toda_tabela_com_loja_id_tem_rls(db: AsyncSession):
    """Protege fases futuras: tabela de negócio nova sem RLS quebra este teste."""
    com_loja = {t.name for t in Base.metadata.sorted_tables if "loja_id" in t.c} | {"loja"}
    linhas = (
        await db.execute(
            text(
                """
                SELECT c.relname, c.relrowsecurity,
                       EXISTS (SELECT 1 FROM pg_policy p WHERE p.polrelid = c.oid) AS tem_politica
                FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind = 'r'
                """
            )
        )
    ).all()
    estado = {nome: (rls, pol) for nome, rls, pol in linhas}
    for tabela in com_loja:
        assert estado[tabela] == (True, True), f"tabela {tabela} sem RLS/política"
