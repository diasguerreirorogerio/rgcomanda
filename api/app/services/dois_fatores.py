"""Login em duas etapas (TOTP, RFC 6238) para dono, gerente e plataforma.

O segredo fica cifrado no banco. O código de 6 dígitos vem de um app
autenticador (Google Authenticator, Microsoft Authenticator, 1Password...).
Códigos de recuperação (uso único) cobrem a perda do celular; o dono da loja
(ou a plataforma) também pode desligar a etapa extra de outro usuário.

No login, quem tem a etapa extra recebe um desafio de 5 minutos no lugar dos
tokens e conclui em `/auth/login/2fa` com o código.
"""

import base64
import hashlib
import hmac
import json
import secrets
import struct
import time
import uuid
from typing import Any
from urllib.parse import quote, urlencode

from app.erros import ErroApi
from app.models import Usuario
from app.redis import get_redis
from app.services.cifra import cifrar, decifrar

PERFIS_2FA = ("dono", "gerente", "superadmin")
PASSO_S = 30
DIGITOS = 6
DESAFIO_S = 300
PENDENTE_S = 600
MAX_TENTATIVAS = 5
QTD_RECUPERACAO = 8
EMISSOR = "RG Comanda"

_PREFIXO = "rgcomanda:2fa"
_CODIGO_INVALIDO = ErroApi("codigo_invalido", "Código incorreto ou vencido.", 400)


# --- TOTP -----------------------------------------------------------------------------


def novo_segredo() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _chave(segredo: str) -> bytes:
    return base64.b32decode(segredo + "=" * (-len(segredo) % 8), casefold=True)


def codigo(segredo: str, passo: int) -> str:
    mac = hmac.new(_chave(segredo), struct.pack(">Q", passo), hashlib.sha1).digest()
    pos = mac[-1] & 0x0F
    valor = struct.unpack(">I", mac[pos : pos + 4])[0] & 0x7FFFFFFF
    return str(valor % 10**DIGITOS).zfill(DIGITOS)


def passo_atual(agora: float | None = None) -> int:
    return int((agora if agora is not None else time.time()) // PASSO_S)


def passo_do_codigo(segredo: str, informado: str, agora: float | None = None) -> int | None:
    """Aceita o passo atual e um de cada lado (relógio do celular adiantado ou
    atrasado). Devolve o passo que bateu."""
    informado = "".join(ch for ch in informado if ch.isdigit())
    if len(informado) != DIGITOS:
        return None
    atual = passo_atual(agora)
    for p in (atual, atual - 1, atual + 1):
        if hmac.compare_digest(codigo(segredo, p), informado):
            return p
    return None


def uri(segredo: str, conta: str) -> str:
    rotulo = quote(f"{EMISSOR}:{conta}")
    query = urlencode({"secret": segredo, "issuer": EMISSOR, "digits": DIGITOS, "period": PASSO_S})
    return f"otpauth://totp/{rotulo}?{query}"


# --- Recuperação ----------------------------------------------------------------------

_LETRAS = "abcdefghjkmnpqrstuvwxyz23456789"


def _hash(c: str) -> str:
    return hashlib.sha256("".join(c.lower().split()).replace("-", "").encode()).hexdigest()


def novos_codigos_recuperacao() -> tuple[list[str], list[str]]:
    codigos = []
    for _ in range(QTD_RECUPERACAO):
        bruto = "".join(secrets.choice(_LETRAS) for _ in range(10))
        codigos.append(f"{bruto[:5]}-{bruto[5:]}")
    return codigos, [_hash(c) for c in codigos]


# --- Usuário --------------------------------------------------------------------------


def permitido(usuario: Usuario) -> bool:
    return usuario.perfil in PERFIS_2FA


def segredo_do_usuario(usuario: Usuario) -> str | None:
    if not usuario.totp_ativo or not usuario.totp_segredo:
        return None
    return decifrar(usuario.totp_segredo).get("segredo")


async def conferir(usuario: Usuario, informado: str) -> str:
    """Confere o código do app (sem reuso do mesmo código) ou um código de
    recuperação (que é gasto). Devolve "totp" ou "recuperacao"."""
    segredo = segredo_do_usuario(usuario)
    if segredo is None:
        raise ErroApi("2fa_desligado", "A verificação em duas etapas não está ligada.", 409)
    passo = passo_do_codigo(segredo, informado)
    if passo is not None:
        # Um código vale uma vez: quem o viu por cima do ombro não entra depois.
        novo = await get_redis().set(
            f"{_PREFIXO}:usado:{usuario.id}:{passo}", "1", ex=PASSO_S * 4, nx=True
        )
        if not novo:
            raise _CODIGO_INVALIDO
        return "totp"
    h = _hash(informado)
    restantes = list(usuario.totp_recuperacao or [])
    if any(hmac.compare_digest(h, x) for x in restantes):
        usuario.totp_recuperacao = [x for x in restantes if x != h]
        return "recuperacao"
    raise _CODIGO_INVALIDO


def ligar(usuario: Usuario, segredo: str) -> list[str]:
    codigos, hashes = novos_codigos_recuperacao()
    usuario.totp_segredo = cifrar({"segredo": segredo})
    usuario.totp_ativo = True
    usuario.totp_recuperacao = hashes
    return codigos


def desligar(usuario: Usuario) -> None:
    usuario.totp_segredo = None
    usuario.totp_ativo = False
    usuario.totp_recuperacao = None


# --- Cadastro pendente (antes de confirmar o primeiro código) --------------------------


async def guardar_pendente(usuario_id: uuid.UUID, segredo: str) -> None:
    await get_redis().set(
        f"{_PREFIXO}:pendente:{usuario_id}", cifrar({"segredo": segredo}), ex=PENDENTE_S
    )


async def ler_pendente(usuario_id: uuid.UUID) -> str | None:
    bruto = await get_redis().get(f"{_PREFIXO}:pendente:{usuario_id}")
    if not bruto:
        return None
    return decifrar(bruto if isinstance(bruto, str) else bruto.decode()).get("segredo")


async def apagar_pendente(usuario_id: uuid.UUID) -> None:
    await get_redis().delete(f"{_PREFIXO}:pendente:{usuario_id}")


# --- Desafio do login -----------------------------------------------------------------


def _chave_desafio(token: str) -> str:
    return f"{_PREFIXO}:desafio:{hashlib.sha256(token.encode()).hexdigest()}"


async def criar_desafio(usuario: Usuario) -> str:
    token = secrets.token_urlsafe(32)
    dados = {"usuario_id": str(usuario.id), "tentativas": 0}
    await get_redis().set(_chave_desafio(token), json.dumps(dados), ex=DESAFIO_S)
    return token


async def ler_desafio(token: str) -> dict[str, Any]:
    bruto = await get_redis().get(_chave_desafio(token))
    if not bruto:
        raise ErroApi(
            "desafio_expirado", "O tempo para digitar o código acabou. Entre de novo.", 401
        )
    return json.loads(bruto)


async def errou_desafio(token: str, dados: dict[str, Any]) -> None:
    """Conta a tentativa errada; na quinta, o desafio acaba e o login recomeça."""
    r = get_redis()
    chave = _chave_desafio(token)
    dados["tentativas"] = int(dados.get("tentativas", 0)) + 1
    if dados["tentativas"] >= MAX_TENTATIVAS:
        await r.delete(chave)
        return
    ttl = await r.ttl(chave)
    await r.set(chave, json.dumps(dados), ex=max(int(ttl), 1))


async def encerrar_desafio(token: str) -> None:
    await get_redis().delete(_chave_desafio(token))
