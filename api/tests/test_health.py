from unittest.mock import AsyncMock, patch

from httpx import AsyncClient

from app.config import get_settings


async def test_health_ok(client: AsyncClient) -> None:
    r = await client.get("/api/health")
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["status"] == "ok"
    assert corpo["produto"] == "RG Comanda"
    assert corpo["checks"] == {"banco": "ok", "redis": "ok"}
    assert corpo["versao"] == get_settings().app_versao


async def test_health_mostra_versao_da_imagem(client: AsyncClient, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "app_versao", "3c067f0")
    r = await client.get("/api/health")
    assert r.json()["versao"] == "3c067f0"


async def test_health_redis_fora_retorna_503(client: AsyncClient) -> None:
    falho = AsyncMock()
    falho.ping.side_effect = ConnectionError("redis fora")
    with patch("app.routers.health.get_redis", return_value=falho):
        r = await client.get("/api/health")
    assert r.status_code == 503
    assert r.json()["checks"]["redis"] == "falha"
    assert r.json()["checks"]["banco"] == "ok"
