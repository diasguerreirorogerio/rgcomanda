"""Perfis de usuário e quem acessa cada área.

O front espelha estas regras em `web/src/shared/perfis.ts`.
"""

from typing import Literal

Perfil = Literal["superadmin", "dono", "gerente", "caixa", "atendente", "cozinha"]

PERFIS: tuple[Perfil, ...] = ("superadmin", "dono", "gerente", "caixa", "atendente", "cozinha")
PERFIS_LOJA: tuple[Perfil, ...] = ("dono", "gerente", "caixa", "atendente", "cozinha")

# Nível hierárquico: "atendente ou superior" = nível >= NIVEL["atendente"].
NIVEL: dict[str, int] = {
    "cozinha": 1,
    "atendente": 2,
    "caixa": 3,
    "gerente": 4,
    "dono": 5,
    "superadmin": 6,
}

AREAS: dict[str, tuple[Perfil, ...]] = {
    "painel": ("cozinha", "atendente", "caixa", "gerente", "dono"),
    "atendente": ("atendente", "caixa", "gerente", "dono"),
    "caixa": ("caixa", "gerente", "dono"),
    "admin": ("gerente", "dono"),
    "plataforma": ("superadmin",),
}


def no_minimo(perfil: str) -> tuple[Perfil, ...]:
    """Perfis de loja com nível igual ou superior ao informado."""
    return tuple(p for p in PERFIS_LOJA if NIVEL[p] >= NIVEL[perfil])


def pode_gerenciar(ator: str, alvo: str) -> bool:
    """Quem pode criar/editar usuários de qual perfil.

    Dono gerencia todos os perfis da loja; gerente só os operacionais
    (caixa, atendente, cozinha). Ninguém cria superadmin pela loja.
    """
    if alvo not in PERFIS_LOJA:
        return False
    if ator == "dono":
        return True
    if ator == "gerente":
        return NIVEL[alvo] < NIVEL["gerente"]
    return False
