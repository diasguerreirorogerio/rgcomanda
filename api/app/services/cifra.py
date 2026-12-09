"""Cifra de segredos por loja (credenciais do PSP) com Fernet.

A chave mestra vem de FERNET_KEY. Em desenvolvimento e testes, sem chave
definida, deriva uma do JWT_SECRET (produção exige FERNET_KEY: ver config)."""

import base64
import hashlib
import json
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings
from app.erros import ErroApi


@lru_cache
def _fernet() -> Fernet:
    s = get_settings()
    chave = s.fernet_key
    if not chave or chave == "gerar_com_cryptography":
        chave = base64.urlsafe_b64encode(hashlib.sha256(s.jwt_secret.encode()).digest()).decode()
    return Fernet(chave.encode())


def cifrar(dados: dict[str, Any]) -> str:
    return _fernet().encrypt(json.dumps(dados).encode()).decode()


def decifrar(token: str | None) -> dict[str, Any]:
    if not token:
        return {}
    try:
        return json.loads(_fernet().decrypt(token.encode()))
    except InvalidToken:
        raise ErroApi(
            "credenciais_ilegiveis",
            "Não foi possível ler as credenciais do Pix. Cadastre-as de novo.",
            409,
        ) from None
