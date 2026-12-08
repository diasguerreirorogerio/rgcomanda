from app.config import COMPANY_NAME, PRODUCT_NAME, Settings


def test_marca_centralizada() -> None:
    s = Settings()
    assert PRODUCT_NAME == "RG Comanda"
    assert COMPANY_NAME == "RG Connect"
    assert s.rodape == "RG Comanda · uma solução RG Connect"


def test_ambiente_de_teste() -> None:
    assert Settings().app_env == "test"


def test_producao_exige_segredos_fortes() -> None:
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(app_env="prod", jwt_secret="trocar", fernet_key="x" * 44)
    with pytest.raises(ValidationError):
        Settings(app_env="prod", jwt_secret="y" * 40, fernet_key="")
    assert Settings(app_env="prod", jwt_secret="y" * 40, fernet_key="x" * 44).app_env == "prod"
