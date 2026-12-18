import re
import uuid
from datetime import datetime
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

    _email = field_validator("email")(normalizar_email)


class UsuarioAtualizar(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=254)
    senha: str | None = Field(default=None, min_length=8, max_length=200)
    perfil: PerfilLoja | None = None
    ativo: bool | None = None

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
    ultimo_login: datetime | None
    criado_em: datetime
