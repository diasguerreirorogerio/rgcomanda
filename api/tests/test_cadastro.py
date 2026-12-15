"""Cadastro público de lojas."""

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Loja, PontoAtendimento, Produto, Usuario
from tests.fabrica import criar_loja

CORPO = {
    "loja_nome": "Café da Esquina",
    "slug": "cafe-da-esquina",
    "telefone": "(62) 99999-0000",
    "dono_nome": "Rita",
    "email": "Rita@Cafe.com.br",
    "senha": "senha-da-rita",
    "aceite_termos": True,
}


@pytest.fixture
def aberto(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "cadastro_aberto", True)


async def test_cadastro_fechado_por_padrao(client: AsyncClient):
    assert (await client.get("/api/cadastro")).json()["aberto"] is False
    r = await client.post("/api/cadastro", json=CORPO)
    assert r.status_code == 403 and r.json()["erro"] == "cadastro_fechado"


async def test_cadastro_cria_loja_completa_e_entra(client: AsyncClient, db: AsyncSession, aberto):
    assert (await client.get("/api/cadastro")).json()["aberto"] is True
    r = await client.post("/api/cadastro", json=CORPO)
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["access_token"]
    assert corpo["usuario"]["perfil"] == "dono"
    assert corpo["usuario"]["loja"]["slug"] == "cafe-da-esquina"
    assert "rgc_refresh=" in r.headers["set-cookie"]

    loja = await db.scalar(select(Loja).where(Loja.slug == "cafe-da-esquina"))
    assert loja.plano == "free" and loja.telefone == "(62) 99999-0000"
    dono = await db.scalar(select(Usuario).where(Usuario.loja_id == loja.id))
    assert dono.email == "rita@cafe.com.br"
    n_pontos = await db.scalar(
        select(func.count())
        .select_from(PontoAtendimento)
        .where(PontoAtendimento.loja_id == loja.id)
    )
    assert n_pontos == 11  # 10 mesas + balcão
    n_produtos = await db.scalar(
        select(func.count()).select_from(Produto).where(Produto.loja_id == loja.id)
    )
    assert n_produtos > 0


async def test_cadastro_valida(client: AsyncClient, db: AsyncSession, aberto):
    await criar_loja(db, slug="ocupado")
    casos = [
        ({**CORPO, "aceite_termos": False}, 422),
        ({k: v for k, v in CORPO.items() if k != "aceite_termos"}, 422),
        ({**CORPO, "slug": "Com Espaço"}, 422),
        ({**CORPO, "slug": "admin"}, 422),
        ({**CORPO, "senha": "curta"}, 422),
        ({**CORPO, "senha": "rgcomanda123"}, 422),
        ({**CORPO, "slug": "ocupado"}, 409),
    ]
    for corpo, status in casos:
        r = await client.post("/api/cadastro", json=corpo)
        assert r.status_code == status, (corpo, r.text)


async def test_cadastro_tem_limite_por_ip(client: AsyncClient, aberto):
    codigos = []
    for i in range(4):
        r = await client.post("/api/cadastro", json={**CORPO, "slug": f"loja-{i}"})
        codigos.append(r.status_code)
    assert codigos == [201, 201, 201, 429]
