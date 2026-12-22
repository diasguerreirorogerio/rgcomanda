"""Autenticação: login, refresh rotativo em cookie httpOnly e logout."""

import uuid
from typing import Any

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.erros import ErroApi, corpo_erro
from app.models import Usuario
from app.ratelimit import limitar
from app.schemas.auth import (
    Codigo2faEntrada,
    Desafio2faSaida,
    Desligar2faEntrada,
    EsqueciEntrada,
    Login2faEntrada,
    LoginEntrada,
    RedefinirEntrada,
    TokenSaida,
    TrocarSenhaEntrada,
)
from app.security import verificar_senha
from app.services import aparelhos, dois_fatores, qrcodes
from app.services import auth as servico
from app.services.eventos import registrar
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


def _aparelho(request: Request) -> str | None:
    return aparelhos.descrever(request.headers.get("user-agent"))


def _ip(request: Request) -> str:
    return request.client.host if request.client else "desconhecido"


@router.post("/login", response_model=TokenSaida | Desafio2faSaida)
async def login(
    dados: LoginEntrada,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenSaida | Desafio2faSaida:
    """Com a verificação em duas etapas ligada, a senha certa devolve
    `precisa_2fa` e um `desafio`; o login termina em `/auth/login/2fa`."""
    await limitar(f"login:ip:{_ip(request)}", limite=5)
    resultado = await servico.login(db, dados.loja, dados.email, dados.senha, _aparelho(request))
    if isinstance(resultado, servico.Desafio2fa):
        return Desafio2faSaida(desafio=resultado.token, expira_em=resultado.expira_em)
    saida, refresh = resultado
    _gravar_cookie(response, refresh)
    return saida


@router.post("/login/2fa", response_model=TokenSaida)
async def login_2fa(
    dados: Login2faEntrada,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> TokenSaida:
    await limitar(f"login2fa:ip:{_ip(request)}", limite=10)
    saida, refresh = await servico.concluir_2fa(db, dados.desafio, dados.codigo, _aparelho(request))
    _gravar_cookie(response, refresh)
    return saida


# --- Verificação em duas etapas (configuração pelo próprio usuário) -----------------


async def _usuario(db: AsyncSession, principal: Principal) -> Usuario:
    usuario = await db.scalar(
        select(Usuario).where(Usuario.id == principal.usuario_id).with_for_update()
    )
    if usuario is None:
        raise ErroApi("sessao_expirada", "Sua sessão expirou. Faça login novamente.", 401)
    return usuario


def _situacao(usuario: Usuario) -> dict[str, Any]:
    return {
        "ativo": usuario.totp_ativo,
        "permitido": dois_fatores.permitido(usuario),
        "codigos_recuperacao_restantes": len(usuario.totp_recuperacao or []),
    }


@router.get("/2fa")
async def ver_2fa(
    principal: Principal = Depends(principal_atual), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    return _situacao(await _usuario(db, principal))


@router.post("/2fa/iniciar")
async def iniciar_2fa(
    principal: Principal = Depends(principal_atual), db: AsyncSession = Depends(get_db)
) -> dict[str, Any]:
    """Gera o segredo para o app autenticador (QR Code com a `uri`). Só passa a
    valer depois de confirmar um código em `/auth/2fa/ativar`."""
    usuario = await _usuario(db, principal)
    if not dois_fatores.permitido(usuario):
        raise ErroApi(
            "2fa_nao_permitido",
            "A verificação em duas etapas é para dono, gerente e plataforma.",
            403,
        )
    if usuario.totp_ativo:
        raise ErroApi("2fa_ja_ativo", "A verificação em duas etapas já está ligada.", 409)
    await limitar(f"2fa:iniciar:{usuario.id}", limite=10)
    segredo = dois_fatores.novo_segredo()
    await dois_fatores.guardar_pendente(usuario.id, segredo)
    await db.commit()
    uri = dois_fatores.uri(segredo, usuario.email)
    return {"segredo": segredo, "uri": uri, "qr": qrcodes.data_uri_png(uri)}


@router.post("/2fa/ativar")
async def ativar_2fa(
    dados: Codigo2faEntrada,
    principal: Principal = Depends(principal_atual),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    usuario = await _usuario(db, principal)
    await limitar(f"2fa:ativar:{usuario.id}", limite=10)
    if usuario.totp_ativo:
        raise ErroApi("2fa_ja_ativo", "A verificação em duas etapas já está ligada.", 409)
    segredo = await dois_fatores.ler_pendente(usuario.id)
    if segredo is None:
        raise ErroApi("2fa_nao_iniciado", "Comece de novo: gere um novo QR Code.", 409)
    if dois_fatores.passo_do_codigo(segredo, dados.codigo) is None:
        raise ErroApi("codigo_invalido", "Código incorreto ou vencido.", 400)
    codigos = dois_fatores.ligar(usuario, segredo)
    await dois_fatores.apagar_pendente(usuario.id)
    if usuario.loja_id:
        registrar(
            db,
            usuario.loja_id,
            "usuario.2fa_ligado",
            ref_tabela="usuario",
            ref_id=usuario.id,
            usuario_id=usuario.id,
        )
    await db.commit()
    return {**_situacao(usuario), "codigos_recuperacao": codigos}


@router.post("/2fa/desativar")
async def desativar_2fa(
    dados: Desligar2faEntrada,
    principal: Principal = Depends(principal_atual),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Pede a senha e um código (do app ou de recuperação)."""
    usuario = await _usuario(db, principal)
    await limitar(f"2fa:desativar:{usuario.id}", limite=5)
    if not verificar_senha(dados.senha, usuario.senha_hash):
        raise ErroApi("senha_atual_incorreta", "A senha atual não confere.", 400)
    await dois_fatores.conferir(usuario, dados.codigo)
    dois_fatores.desligar(usuario)
    if usuario.loja_id:
        registrar(
            db,
            usuario.loja_id,
            "usuario.2fa_desligado",
            ref_tabela="usuario",
            ref_id=usuario.id,
            usuario_id=usuario.id,
        )
    await db.commit()
    return _situacao(usuario)


@router.post("/2fa/recuperacao")
async def novos_codigos(
    dados: Codigo2faEntrada,
    principal: Principal = Depends(principal_atual),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Troca os códigos de recuperação (os antigos deixam de valer)."""
    usuario = await _usuario(db, principal)
    await limitar(f"2fa:recuperacao:{usuario.id}", limite=5)
    await dois_fatores.conferir(usuario, dados.codigo)
    codigos, hashes = dois_fatores.novos_codigos_recuperacao()
    usuario.totp_recuperacao = hashes
    await db.commit()
    return {**_situacao(usuario), "codigos_recuperacao": codigos}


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


# --- Aparelhos conectados ----------------------------------------------------------------


@router.get("/aparelhos")
async def listar_aparelhos(
    rgc_refresh: str | None = Cookie(default=None),
    principal: Principal = Depends(principal_atual),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Onde a conta do próprio usuário está aberta (navegador e sistema)."""
    return await aparelhos.listar(db, principal.usuario_id, rgc_refresh)


@router.post("/aparelhos/encerrar-outros")
async def encerrar_outros_aparelhos(
    rgc_refresh: str | None = Cookie(default=None),
    principal: Principal = Depends(principal_atual),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    return {"encerrados": await aparelhos.encerrar_outros(db, principal.usuario_id, rgc_refresh)}


@router.delete("/aparelhos/{aparelho_id}", status_code=204)
async def encerrar_aparelho(
    aparelho_id: uuid.UUID,
    principal: Principal = Depends(principal_atual),
    db: AsyncSession = Depends(get_db),
) -> None:
    """O acesso cai quando o token curto daquele aparelho vencer (até 30 min)."""
    await aparelhos.encerrar(db, principal.usuario_id, aparelho_id)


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
        db, principal.usuario_id, dados.senha_atual, dados.nova_senha, _aparelho(request)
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
