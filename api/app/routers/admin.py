"""Administração da loja. Nesta fase: usuários e perfis."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.erros import ErroApi
from app.models import Usuario
from app.perfis import AREAS, pode_gerenciar
from app.schemas.usuario import UsuarioAtualizar, UsuarioCriar, UsuarioSaida
from app.security import hash_senha
from app.services import dois_fatores
from app.services.auth import revogar_sessoes_do_usuario
from app.services.eventos import registrar
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin", tags=["admin"])

admin = exigir_perfil(*AREAS["admin"])

_EMAIL_EM_USO = ErroApi("email_em_uso", "Já existe um usuário com este e-mail na loja.", 409)
_NAO_ENCONTRADO = ErroApi("nao_encontrado", "Usuário não encontrado.", 404)


def _checar_permissao(ator: Principal, perfil_alvo: str) -> None:
    if not pode_gerenciar(ator.perfil, perfil_alvo):
        raise ErroApi(
            "perfil_nao_permitido",
            "Seu perfil não pode gerenciar usuários com este perfil.",
            403,
            {"perfil": perfil_alvo},
        )


@router.get("/usuarios", response_model=list[UsuarioSaida])
async def listar_usuarios(
    _: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[Usuario]:
    # O RLS já restringe à loja; o filtro explícito é a primeira barreira.
    return list(await db.scalars(select(Usuario).order_by(Usuario.nome)))


@router.post("/usuarios", response_model=UsuarioSaida, status_code=201)
async def criar_usuario(
    dados: UsuarioCriar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Usuario:
    _checar_permissao(ator, dados.perfil)
    usuario = Usuario(
        loja_id=ator.loja_id,
        nome=dados.nome.strip(),
        email=dados.email,
        senha_hash=hash_senha(dados.senha),
        perfil=dados.perfil,
        comissao_percentual=dados.comissao_percentual,
    )
    db.add(usuario)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise _EMAIL_EM_USO from None
    await db.refresh(usuario)
    return usuario


@router.patch("/usuarios/{usuario_id}", response_model=UsuarioSaida)
async def atualizar_usuario(
    usuario_id: uuid.UUID,
    dados: UsuarioAtualizar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Usuario:
    usuario = await db.scalar(
        select(Usuario).where(Usuario.id == usuario_id, Usuario.loja_id == ator.loja_id)
    )
    if usuario is None:
        raise _NAO_ENCONTRADO

    _checar_permissao(ator, usuario.perfil)
    if dados.perfil is not None:
        _checar_permissao(ator, dados.perfil)

    proprio = usuario.id == ator.usuario_id
    if proprio and dados.perfil is not None and dados.perfil != usuario.perfil:
        raise ErroApi("proprio_perfil", "Você não pode alterar o seu próprio perfil.", 400)
    if proprio and dados.ativo is False:
        raise ErroApi("proprio_usuario", "Você não pode desativar o seu próprio usuário.", 400)

    derrubar_sessoes = False
    if dados.nome is not None:
        usuario.nome = dados.nome.strip()
    if dados.email is not None:
        usuario.email = dados.email
    if dados.perfil is not None and dados.perfil != usuario.perfil:
        usuario.perfil = dados.perfil
        derrubar_sessoes = True
    if dados.senha is not None:
        usuario.senha_hash = hash_senha(dados.senha)
        derrubar_sessoes = True
    if dados.ativo is not None:
        derrubar_sessoes = derrubar_sessoes or (usuario.ativo and not dados.ativo)
        usuario.ativo = dados.ativo
    if "comissao_percentual" in dados.model_fields_set:
        usuario.comissao_percentual = dados.comissao_percentual

    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise _EMAIL_EM_USO from None
    await db.commit()

    if derrubar_sessoes:
        # refresh_token não é tabela de loja: revoga em transação de sistema.
        await _revogar_fora_da_loja(usuario.id)
    await db.refresh(usuario)
    return usuario


@router.delete("/usuarios/{usuario_id}/2fa", response_model=UsuarioSaida)
async def desligar_2fa(
    usuario_id: uuid.UUID,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Usuario:
    """Para quem perdeu o celular: tira a verificação em duas etapas de outro
    usuário que o seu perfil gerencia. A própria é desligada em /auth/2fa."""
    usuario = await db.scalar(
        select(Usuario).where(Usuario.id == usuario_id, Usuario.loja_id == ator.loja_id)
    )
    if usuario is None:
        raise _NAO_ENCONTRADO
    if usuario.id == ator.usuario_id:
        raise ErroApi("proprio_usuario", "Desligue a sua em Minha conta, com o código.", 400)
    _checar_permissao(ator, usuario.perfil)  # na prática, o dono desliga a do gerente
    dois_fatores.desligar(usuario)
    registrar(
        db,
        ator.loja_id,
        "usuario.2fa_desligado",
        ref_tabela="usuario",
        ref_id=usuario.id,
        usuario_id=ator.usuario_id,
    )
    await db.commit()
    await _revogar_fora_da_loja(usuario.id)
    await db.refresh(usuario)
    return usuario


async def _revogar_fora_da_loja(usuario_id: uuid.UUID) -> None:
    async with SessionLocal() as sistema:
        await revogar_sessoes_do_usuario(sistema, usuario_id)
        await sistema.commit()
