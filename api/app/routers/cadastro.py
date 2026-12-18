"""Cadastro público de lojas (sem passar pelo superadmin).

Ligado por `CADASTRO_ABERTO=true`. A loja nasce no plano free, com mesas,
balcão e cardápio de exemplo, e o dono já sai logado.
"""

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.erros import ErroApi
from app.ratelimit import limitar
from app.routers.auth import _gravar_cookie, _ip
from app.routers.plataforma import _SLUG, RESERVADOS
from app.schemas.auth import TokenSaida
from app.schemas.usuario import normalizar_email
from app.security import SENHA_EXEMPLO
from app.services import assinatura
from app.services import auth as servico_auth
from app.services.onboarding import criar_loja

router = APIRouter(prefix="/cadastro", tags=["cadastro"])


class Cadastro(BaseModel):
    loja_nome: str = Field(min_length=2, max_length=120)
    slug: str = Field(min_length=2, max_length=60)
    telefone: str | None = Field(default=None, max_length=20)
    dono_nome: str = Field(min_length=2, max_length=120)
    email: str = Field(max_length=254)
    senha: str = Field(min_length=8, max_length=128)
    aceite_termos: Literal[True]

    _email = field_validator("email")(normalizar_email)

    @field_validator("loja_nome", "dono_nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        return v.strip()

    @field_validator("senha")
    @classmethod
    def _senha(cls, v: str) -> str:
        if v == SENHA_EXEMPLO:
            raise ValueError("escolha outra senha")
        return v

    @field_validator("slug")
    @classmethod
    def _slug(cls, v: str) -> str:
        v = v.strip().lower()
        if not _SLUG.match(v):
            raise ValueError("use só letras minúsculas, números e hífen")
        if v in RESERVADOS:
            raise ValueError("este endereço é reservado")
        return v


@router.get("")
async def info(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    cfg = await assinatura.ler_config(db)
    return {
        "aberto": get_settings().cadastro_aberto,
        "precos": {p: str(assinatura.preco(cfg, p)) for p in assinatura.PLANOS},
    }


@router.post("", response_model=TokenSaida, status_code=201)
async def cadastrar(
    dados: Cadastro, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> TokenSaida:
    if not get_settings().cadastro_aberto:
        raise ErroApi(
            "cadastro_fechado",
            "O cadastro de novas lojas não está aberto. Fale com a equipe da plataforma.",
            403,
        )
    await limitar(f"cadastro:ip:{_ip(request)}", limite=3, janela_s=3600)
    await criar_loja(
        db,
        dados_loja={"nome": dados.loja_nome, "telefone": dados.telefone, "plano": "free"},
        slug=dados.slug,
        dono_nome=dados.dono_nome,
        dono_email=dados.email,
        dono_senha=dados.senha,
    )
    resultado = await servico_auth.login(db, dados.slug, dados.email, dados.senha)
    assert not isinstance(resultado, servico_auth.Desafio2fa)  # usuário novo: sem 2FA
    saida, refresh = resultado
    _gravar_cookie(response, refresh)
    return saida
