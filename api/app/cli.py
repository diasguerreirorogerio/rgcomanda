"""Comandos de manutenção para rodar no servidor.

    docker compose exec api python -m app.cli nova-senha <loja> <email>
    docker compose exec api python -m app.cli nova-senha --superadmin <email>
    docker compose exec api python -m app.cli proteger-exemplo

`nova-senha` gera uma senha aleatória para um usuário e a mostra uma única vez
(útil quando não há e-mail configurado para o "esqueci minha senha").
`proteger-exemplo` faz o mesmo para todos os usuários da loja de exemplo
`pao-quente` que ainda usam a senha publicada no guia.
"""

import argparse
import asyncio
import secrets
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal, engine
from app.models import Loja, Usuario
from app.security import SENHA_EXEMPLO, hash_senha, verificar_senha
from app.services.auth import revogar_sessoes_do_usuario

SLUG_EXEMPLO = "pao-quente"


def gerar_senha() -> str:
    return secrets.token_urlsafe(12)


async def _definir(db: AsyncSession, usuario: Usuario) -> str:
    senha = gerar_senha()
    usuario.senha_hash = hash_senha(senha)
    await revogar_sessoes_do_usuario(db, usuario.id)
    return senha


async def nova_senha(db: AsyncSession, loja_slug: str | None, email: str) -> str | None:
    email = email.strip().lower()
    q = select(Usuario).where(Usuario.email == email)
    if loja_slug:
        loja = await db.scalar(select(Loja).where(Loja.slug == loja_slug.strip().lower()))
        if loja is None:
            return None
        q = q.where(Usuario.loja_id == loja.id)
    else:
        q = q.where(Usuario.loja_id.is_(None))
    usuario = await db.scalar(q)
    if usuario is None:
        return None
    senha = await _definir(db, usuario)
    await db.commit()
    return senha


async def proteger_exemplo(db: AsyncSession) -> list[tuple[str, str]]:
    loja = await db.scalar(select(Loja).where(Loja.slug == SLUG_EXEMPLO))
    if loja is None:
        return []
    trocadas = []
    for u in await db.scalars(
        select(Usuario).where(Usuario.loja_id == loja.id).order_by(Usuario.email)
    ):
        if verificar_senha(SENHA_EXEMPLO, u.senha_hash):
            trocadas.append((u.email, await _definir(db, u)))
    await db.commit()
    return trocadas


async def _rodar(args: argparse.Namespace) -> int:
    async with SessionLocal() as db:
        if args.comando == "nova-senha":
            loja = None if args.superadmin else args.loja
            email = args.loja if args.superadmin else args.email
            if not email:
                print("Informe a loja e o e-mail (ou --superadmin e o e-mail).")
                return 2
            senha = await nova_senha(db, loja, email)
            if senha is None:
                print("Usuário não encontrado.")
                return 1
            print(f"Nova senha de {email}: {senha}")
            print("Anote agora: ela não aparece de novo. As sessões abertas foram encerradas.")
        else:
            trocadas = await proteger_exemplo(db)
            if not trocadas:
                print("Nenhum usuário da loja de exemplo usa a senha publicada.")
            for email, senha in trocadas:
                print(f"{email}: {senha}")
            if trocadas:
                print("Anote agora: as senhas não aparecem de novo.")
    await engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="comando", required=True)
    ns = sub.add_parser("nova-senha", help="gera uma senha nova para um usuário")
    ns.add_argument("--superadmin", action="store_true")
    ns.add_argument("loja", help="slug da loja (ou o e-mail, com --superadmin)")
    ns.add_argument("email", nargs="?")
    sub.add_parser("proteger-exemplo", help="troca as senhas públicas da loja de exemplo")
    return asyncio.run(_rodar(p.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
