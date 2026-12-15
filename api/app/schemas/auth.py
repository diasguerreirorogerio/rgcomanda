import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class LoginEntrada(BaseModel):
    loja: str | None = Field(
        default=None,
        description="Slug da loja. Omitir apenas no login do superadmin da plataforma.",
        max_length=60,
    )
    email: str = Field(max_length=254)
    senha: str = Field(max_length=200)


class TrocarSenhaEntrada(BaseModel):
    senha_atual: str = Field(max_length=200)
    nova_senha: str = Field(min_length=8, max_length=200)


class EsqueciEntrada(BaseModel):
    loja: str | None = Field(default=None, max_length=60)
    email: str = Field(max_length=254)


class RedefinirEntrada(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    nova_senha: str = Field(min_length=8, max_length=200)


class LojaResumo(BaseModel):
    id: uuid.UUID
    nome: str
    slug: str
    cor_primaria: str
    logo_url: str | None


class UsuarioSessao(BaseModel):
    id: uuid.UUID
    nome: str
    email: str
    perfil: str
    loja: LojaResumo | None


class TokenSaida(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expira_em: datetime
    usuario: UsuarioSessao
