from app.config import COMPANY_NAME, PRODUCT_NAME, Settings


def test_marca_centralizada() -> None:
    s = Settings()
    assert PRODUCT_NAME == "RG Comanda"
    assert COMPANY_NAME == "RG Connect"
    assert s.rodape == "RG Comanda · uma solução RG Connect"


def test_ambiente_de_teste() -> None:
    assert Settings().app_env == "test"
