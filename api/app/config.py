"""Configuração central da API, lida de variáveis de ambiente.

Nome do produto e da empresa ficam aqui (`PRODUCT_NAME`, `COMPANY_NAME`)
para não haver texto de marca espalhado pelo código.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PRODUCT_NAME = "RG Comanda"
COMPANY_NAME = "RG Connect"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["dev", "test", "prod"] = "dev"
    # Commit da build (vem da imagem Docker, ver scripts/atualizar.sh).
    app_versao: str = "dev"
    product_name: str = PRODUCT_NAME
    company_name: str = COMPANY_NAME
    public_base_url: str = "http://localhost:5173"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    database_url: str = "postgresql+asyncpg://rgcomanda:rgcomanda@localhost:5432/rgcomanda"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = "dev-inseguro-trocar-em-producao-0123456789"
    jwt_access_min: int = 30
    jwt_refresh_dias: int = 14
    fernet_key: str = ""

    # Cadastro público de lojas em /cadastro (plano free). Desligado por padrão.
    cadastro_aberto: bool = False

    storage_backend: Literal["local", "s3"] = "local"
    storage_path: str = "uploads"
    s3_endpoint: str = ""
    s3_bucket: str = ""
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"
    # URL pública dos arquivos (CDN ou bucket público). Vazio: endpoint/bucket.
    s3_public_url: str = ""

    pix_provider_padrao: str = "fake"
    cartao_provider_padrao: str = "fake"

    # NFC-e pela ApiNotas: padrões usados quando a loja não informa os seus.
    apinotas_url: str = ""
    apinotas_token: str = ""
    # iFood (Merchant API): credenciais do aplicativo; cada loja informa o merchant_id.
    ifood_client_id: str = ""
    ifood_client_secret: str = ""

    superadmin_email: str = ""
    # E-mail (esqueci minha senha). Sem SMTP_HOST, o link vai só para o log.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_usuario: str = ""
    smtp_senha: str = ""
    smtp_remetente: str = ""
    smtp_ssl: bool = False  # True para a porta 465; senão usa STARTTLS
    superadmin_senha: str = ""

    log_level: str = "INFO"

    # Limites por IP e por minuto (0 desliga). Clientes no Wi-Fi da loja
    # saem pelo mesmo IP, por isso os valores são folgados.
    rate_limit_ip_min: int = 1200
    rate_limit_pedidos_ip_min: int = 60

    @model_validator(mode="after")
    def _segredos_de_producao(self) -> "Settings":
        if self.app_env == "prod":
            if len(self.jwt_secret) < 32 or self.jwt_secret == "trocar":
                raise ValueError("JWT_SECRET precisa ter pelo menos 32 caracteres em produção.")
            if not self.fernet_key or self.fernet_key == "gerar_com_cryptography":
                raise ValueError("FERNET_KEY precisa ser definida em produção.")
        return self

    @property
    def rodape(self) -> str:
        return f"{self.product_name} · uma solução {self.company_name}"

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"


@lru_cache
def get_settings() -> Settings:
    return Settings()
