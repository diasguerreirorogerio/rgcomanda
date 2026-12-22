"""Checklist de abertura e fechamento: o gerente monta a lista, a equipe marca
o que fez e fica registrado quem marcou e a que horas."""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import ChecklistMarca, Loja, Usuario
from app.services.eventos import registrar

LISTAS = ("abertura", "fechamento")
# Quem fecha depois da meia-noite ainda está no dia anterior.
VIRADA = timedelta(hours=5)


def dia_de_trabalho(loja: Loja, agora: datetime | None = None) -> date:
    return ((agora or datetime.now(UTC)).astimezone(ZoneInfo(loja.fuso)) - VIRADA).date()


def tarefas(loja: Loja) -> dict[str, list[dict[str, str]]]:
    cfg = (loja.config or {}).get("checklist") or {}
    return {nome: list(cfg.get(nome) or []) for nome in LISTAS}


async def situacao(db: AsyncSession, loja: Loja) -> dict[str, Any]:
    dia = dia_de_trabalho(loja)
    feitas = {
        str(item): (nome, quando)
        for item, nome, quando in await db.execute(
            select(ChecklistMarca.item_id, Usuario.nome, ChecklistMarca.criado_em)
            .outerjoin(Usuario, Usuario.id == ChecklistMarca.usuario_id)
            .where(ChecklistMarca.loja_id == loja.id, ChecklistMarca.dia == dia)
        )
    }
    saida: dict[str, Any] = {"dia": dia.isoformat()}
    for nome, itens in tarefas(loja).items():
        saida[nome] = [
            {
                **i,
                "feito": i["id"] in feitas,
                "por": feitas[i["id"]][0] if i["id"] in feitas else None,
                "em": feitas[i["id"]][1].isoformat() if i["id"] in feitas else None,
            }
            for i in itens
        ]
    return saida


async def marcar(
    db: AsyncSession, loja: Loja, item_id: uuid.UUID, feito: bool, usuario_id: uuid.UUID
) -> dict[str, Any]:
    """Marcar de novo mantém quem marcou primeiro."""
    if not any(i["id"] == str(item_id) for itens in tarefas(loja).values() for i in itens):
        raise ErroApi("nao_encontrado", "Esta tarefa não está mais na lista.", 404)
    dia = dia_de_trabalho(loja)
    if feito:
        await db.execute(
            insert(ChecklistMarca)
            .values(loja_id=loja.id, dia=dia, item_id=item_id, usuario_id=usuario_id)
            .on_conflict_do_nothing()
        )
    else:
        await db.execute(
            delete(ChecklistMarca).where(
                ChecklistMarca.loja_id == loja.id,
                ChecklistMarca.dia == dia,
                ChecklistMarca.item_id == item_id,
            )
        )
    await db.commit()
    return await situacao(db, loja)


async def definir(
    db: AsyncSession, loja_id: uuid.UUID, listas: dict[str, list[str]], usuario_id: uuid.UUID
) -> dict[str, Any]:
    """Troca as listas. Tarefa com o mesmo texto mantém o id, e a marca de hoje."""
    loja = await db.scalar(
        select(Loja)
        .where(Loja.id == loja_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    atuais = tarefas(loja)
    novas: dict[str, list[dict[str, str]]] = {}
    for nome in LISTAS:
        ids = {i["texto"]: i["id"] for i in atuais[nome]}
        novas[nome] = [
            {"id": ids.get(t) or str(uuid.uuid4()), "texto": t}
            for t in dict.fromkeys(listas.get(nome) or [])
        ]
    loja.config = {**(loja.config or {}), "checklist": novas}
    registrar(
        db,
        loja_id,
        "loja.checklist",
        ref_tabela="loja",
        ref_id=loja_id,
        usuario_id=usuario_id,
        dados={"tarefas": sum(len(v) for v in novas.values())},
    )
    await db.commit()
    return await situacao(db, loja)
