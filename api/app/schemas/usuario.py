import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

PerfilLoja = Literal["dono", "gerente", "caixa", "atendente", "cozinha"]

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalizar_email(valor: str) -> str:
    valor = valor.strip().lower()
    if not _EMAIL.match(valor):
        raise ValueError("e-mail inválido")
    return valor


class UsuarioCriar(BaseModel):
    nome: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=254)
    senha: str = Field(min_length=8, max_length=200)
    perfil: PerfilLoja
    # Comissão do garçom (vazio: usa a da loja).
    comissao_percentual: Decimal | None = Field(default=None, ge=0, le=50, decimal_places=2)

    _email = field_validator("email")(normalizar_email)


class UsuarioAtualizar(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=254)
    senha: str | None = Field(default=None, min_length=8, max_length=200)
    perfil: PerfilLoja | None = None
    ativo: bool | None = None
    # Enviar `null` volta a usar a comissão da loja; não enviar mantém.
    comissao_percentual: Decimal | None = Field(default=None, ge=0, le=50, decimal_places=2)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        return normalizar_email(v) if v is not None else None


class UsuarioSaida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    nome: str
    email: str
    perfil: str
    ativo: bool
    totp_ativo: bool = False
    comissao_percentual: Decimal | None = None
    ultimo_login: datetime | None
    criado_em: datetime
