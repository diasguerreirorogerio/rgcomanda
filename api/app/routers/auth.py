"""Autenticação: login, refresh rotativo em cookie httpOnly e logout."""

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.erros import ErroApi, corpo_erro
from app.ratelimit import limitar
from app.schemas.auth import (
    EsqueciEntrada,
    LoginEntrada,
    RedefinirEntrada,
    TokenSaida,
    TrocarSenhaEntrada,
)
from app.services import auth as servico
from app.tenancy import Principal, principal_atual

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE_REFRESH = "rgc_refresh"
COOKIE_PATH = "/api/auth"


def _gravar_cookie(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(
        COOKIE_REFRESH,
        token,
        max_age=s.jwt_refresh_dias * 86400,
        path=COOKIE_PATH,
        httponly=True,
        secure=s.app_env == "prod",
        samesite="strict",
    )


def _apagar_cookie(resp: Response) -> None:
    resp.delete_cookie(COOKIE_REFRESH, path=COOKIE_PATH, httponly=True, samesite="strict")


def _ip(request: Request) -> str:
    return request.client.host if request.client else "desconhecido"


@router.post("/login", response_model=TokenSaida)
async def login(
    dados: LoginEntrada,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenSaida:
    await limitar(f"login:ip:{_ip(request)}", limite=5)
    saida, refresh = await servico.login(db, dados.loja, dados.email, dados.senha)
    _gravar_cookie(response, refresh)
    return saida


@router.post("/refresh", response_model=TokenSaida)
async def refresh(
    response: Response,
    rgc_refresh: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
) -> TokenSaida | JSONResponse:
    try:
        saida, novo = await servico.renovar(db, rgc_refresh)
    except ErroApi as e:
        # Refresh inválido: além do erro, apaga o cookie no navegador.
        erro = JSONResponse(corpo_erro(e.codigo, e.mensagem, e.detalhes), e.status)
        _apagar_cookie(erro)
        return erro
    _gravar_cookie(response, novo)
    return saida


@router.post("/logout", status_code=204)
async def logout(
    response: Response,
    rgc_refresh: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await servico.logout(db, rgc_refresh)
    _apagar_cookie(response)
    response.status_code = 204
    return response


@router.get("/me")
async def me(principal: Principal = Depends(principal_atual)) -> dict:
    return {
        "id": str(principal.usuario_id),
        "nome": principal.nome,
        "email": principal.email,
        "perfil": principal.perfil,
        "loja_id": str(principal.loja_id) if principal.loja_id else None,
    }


@router.post("/senha", response_model=TokenSaida)
async def trocar_senha(
    dados: TrocarSenhaEntrada,
    request: Request,
    response: Response,
    principal: Principal = Depends(principal_atual),
    db: AsyncSession = Depends(get_db),
) -> TokenSaida:
    """O próprio usuário troca a senha (precisa da atual). As outras sessões
    abertas com a senha antiga caem."""
    await limitar(f"senha:usuario:{principal.usuario_id}", limite=5)
    saida, refresh = await servico.trocar_senha(
        db, principal.usuario_id, dados.senha_atual, dados.nova_senha
    )
    _gravar_cookie(response, refresh)
    return saida


@router.post("/esqueci", status_code=204)
async def esqueci(
    dados: EsqueciEntrada, request: Request, db: AsyncSession = Depends(get_db)
) -> Response:
    """Envia por e-mail um link para criar senha nova. Responde igual exista
    ou não a conta."""
    await limitar(f"esqueci:ip:{_ip(request)}", limite=5)
    await limitar(f"esqueci:email:{dados.email.strip().lower()}", limite=3)
    await servico.pedir_reset(db, dados.loja, dados.email)
    return Response(status_code=204)


@router.post("/redefinir", status_code=204)
async def redefinir(
    dados: RedefinirEntrada, request: Request, db: AsyncSession = Depends(get_db)
) -> Response:
    await limitar(f"redefinir:ip:{_ip(request)}", limite=10)
    await servico.redefinir_senha(db, dados.token, dados.nova_senha)
    return Response(status_code=204)
