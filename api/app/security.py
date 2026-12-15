"""Senhas (argon2), JWT de acesso e refresh tokens opacos."""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.config import get_settings

_hasher = PasswordHasher()
# Hash fixo para gastar o mesmo tempo quando o usuário não existe (evita
# descobrir e-mails cadastrados pelo tempo de resposta).
_HASH_FALSO = _hasher.hash("senha-inexistente-para-tempo-constante")

ALGORITMO = "HS256"


def hash_senha(senha: str) -> str:
    return _hasher.hash(senha)


def verificar_senha(senha: str, senha_hash: str | None) -> bool:
    try:
        return _hasher.verify(senha_hash or _HASH_FALSO, senha) and senha_hash is not None
    except (VerificationError, InvalidHashError):
        return False


@dataclass(frozen=True)
class ClaimsAcesso:
    usuario_id: uuid.UUID
    loja_id: uuid.UUID | None
    perfil: str
    expira_em: datetime


def criar_access_token(
    usuario_id: uuid.UUID, loja_id: uuid.UUID | None, perfil: str
) -> tuple[str, datetime]:
    s = get_settings()
    agora = datetime.now(UTC)
    expira = agora + timedelta(minutes=s.jwt_access_min)
    payload = {
        "sub": str(usuario_id),
        "loja": str(loja_id) if loja_id else None,
        "perfil": perfil,
        "typ": "access",
        "iat": agora,
        "exp": expira,
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGORITMO), expira


def decodificar_access_token(token: str) -> ClaimsAcesso | None:
    try:
        p = jwt.decode(
            token,
            get_settings().jwt_secret,
            algorithms=[ALGORITMO],
            options={"require": ["sub", "exp", "typ", "perfil"]},
        )
        if p.get("typ") != "access":
            return None
        return ClaimsAcesso(
            usuario_id=uuid.UUID(p["sub"]),
            loja_id=uuid.UUID(p["loja"]) if p.get("loja") else None,
            perfil=p["perfil"],
            expira_em=datetime.fromtimestamp(p["exp"], UTC),
        )
    except (jwt.PyJWTError, ValueError, KeyError):
        return None


def gerar_refresh_token() -> tuple[str, str]:
    """Devolve (token para o cookie, hash para o banco)."""
    token = secrets.token_urlsafe(48)
    return token, hash_refresh(token)


def hash_refresh(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# Senha dos usuários da loja de exemplo (seed de desenvolvimento). Está
# publicada no guia, então fora de APP_ENV=dev o login com ela é recusado.
SENHA_EXEMPLO = "rgcomanda123"
