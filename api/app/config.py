"""Configuração central da API, lida de variáveis de ambiente.

Nome do produto e da empresa ficam aqui (`PRODUCT_NAME`, `COMPANY_NAME`)
para não haver texto de marca espalhado pelo código.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PRODUCT_NAME = "RG Comanda"
COMPANY_NAME = "RG Connect"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["dev", "test", "prod"] = "dev"
    product_name: str = PRODUCT_NAME
    company_name: str = COMPANY_NAME
    public_base_url: str = "http://localhost:5173"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    database_url: str = "postgresql+asyncpg://rgcomanda:rgcomanda@localhost:5432/rgcomanda"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = "trocar"
    jwt_access_min: int = 30
    jwt_refresh_dias: int = 14
    fernet_key: str = ""

    storage_backend: Literal["local", "s3"] = "local"
    storage_path: str = "/data/uploads"
    s3_endpoint: str = ""
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""

    pix_provider_padrao: str = "fake"

    superadmin_email: str = ""
    superadmin_senha: str = ""

    log_level: str = "INFO"

    @property
    def rodape(self) -> str:
        return f"{self.product_name} · uma solução {self.company_name}"

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"


@lru_cache
def get_settings() -> Settings:
    return Settings()
