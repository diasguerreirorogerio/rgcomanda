"""Cabeçalhos de segurança e limite geral de requisições por IP."""

from httpx import ASGITransport, AsyncClient

from app.config import get_settings
from app.main import create_app


async def test_cabecalhos_de_seguranca(client: AsyncClient):
    r = await client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "strict-transport-security" not in r.headers  # só em produção


async def test_docs_sem_csp_para_o_swagger_funcionar(client: AsyncClient):
    r = await client.get("/api/docs")
    assert "content-security-policy" not in r.headers
    assert r.headers["x-frame-options"] == "DENY"


async def test_limite_geral_por_ip(monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_ip_min", 3)
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as c:
        codigos = [(await c.get("/api/publico/naoexiste")).status_code for _ in range(4)]
        # healthcheck nunca é limitado
        assert (await c.get("/api/health")).status_code in (200, 503)
    assert codigos[:3] == [404, 404, 404]
    assert codigos[3] == 429


async def test_hsts_em_producao(monkeypatch):
    monkeypatch.setattr(get_settings(), "app_env", "prod")
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as c:
        r = await c.get("/api/publico/naoexiste")
    assert r.headers["strict-transport-security"].startswith("max-age=")
