"""Relatórios da loja: JSON para a tela e CSV para planilha."""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja
from app.perfis import AREAS
from app.services import relatorios as rel
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin/relatorios", tags=["relatórios"])

admin = exigir_perfil(*AREAS["admin"])


async def _periodo(
    db: AsyncSession, ator: Principal, de: date | None, ate: date | None
) -> rel.Periodo:
    fuso = await db.scalar(select(Loja.fuso).where(Loja.id == ator.loja_id))
    return rel.periodo(de, ate, fuso or "America/Sao_Paulo")


@router.get("")
async def todos(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Resumo e todos os relatórios do período (padrão: últimos 30 dias)."""
    p = await _periodo(db, ator, de, ate)
    corpo: dict[str, Any] = {
        "resumo": await rel.resumo(db, ator.loja_id, p),
        # Mesma quantidade de dias, logo antes, para comparar.
        "anterior": await rel.resumo(db, ator.loja_id, p.anterior),
    }
    for nome, (fn, _) in rel.RELATORIOS.items():
        corpo[nome] = await fn(db, ator.loja_id, p)
    return corpo


@router.get("/{nome}.csv")
async def csv(
    nome: str,
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    if nome not in rel.RELATORIOS:
        raise ErroApi("nao_encontrado", "Relatório não encontrado.", 404)
    p = await _periodo(db, ator, de, ate)
    fn, colunas = rel.RELATORIOS[nome]
    corpo = rel.para_csv(await fn(db, ator.loja_id, p), colunas)
    arquivo = f"rgcomanda-{nome}-{p.de.isoformat()}-a-{p.ate.isoformat()}.csv"
    return Response(
        corpo,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{arquivo}"'},
    )
