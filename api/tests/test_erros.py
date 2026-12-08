from fastapi import FastAPI, Query
from httpx import ASGITransport, AsyncClient

from app.erros import ErroApi, registrar_handlers


def _app() -> FastAPI:
    app = FastAPI()
    registrar_handlers(app)

    @app.get("/negocio")
    async def negocio() -> None:
        raise ErroApi("produto_indisponivel", "Produto indisponível.", 409, {"item": 1})

    @app.get("/validacao")
    async def validacao(n: int = Query()) -> int:
        return n

    @app.get("/quebra")
    async def quebra() -> None:
        raise RuntimeError("boom")

    return app


async def _get(path: str):  # type: ignore[no-untyped-def]
    t = ASGITransport(app=_app(), raise_app_exceptions=False)
    async with AsyncClient(transport=t, base_url="http://t") as c:
        return await c.get(path)


async def test_erro_de_negocio_no_formato_padrao() -> None:
    r = await _get("/negocio")
    assert r.status_code == 409
    assert r.json() == {
        "erro": "produto_indisponivel",
        "mensagem": "Produto indisponível.",
        "detalhes": {"item": 1},
    }


async def test_404_no_formato_padrao() -> None:
    r = await _get("/nao-existe")
    assert r.status_code == 404
    assert r.json()["erro"] == "nao_encontrado"


async def test_validacao_no_formato_padrao() -> None:
    r = await _get("/validacao?n=abc")
    assert r.status_code == 422
    corpo = r.json()
    assert corpo["erro"] == "validacao"
    assert corpo["detalhes"]["campos"][0]["campo"] == "query.n"


async def test_erro_inesperado_nao_vaza_detalhes() -> None:
    r = await _get("/quebra")
    assert r.status_code == 500
    assert r.json()["erro"] == "erro_interno"
    assert "boom" not in r.text
