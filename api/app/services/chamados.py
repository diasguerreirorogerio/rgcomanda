"""Chamados do cliente: chamar o garçom e pedir a conta."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Chamado, PontoAtendimento, Sessao
from app.services.eventos import publicar, registrar
from app.services.sessao import sessao_para_pedido


async def chamado_aberto(db: AsyncSession, sessao: Sessao, tipo: str) -> Chamado | None:
    return await db.scalar(
        select(Chamado).where(
            Chamado.loja_id == sessao.loja_id,
            Chamado.sessao_id == sessao.id,
            Chamado.tipo == tipo,
            Chamado.status == "aberto",
        )
    )


async def tipos_abertos(db: AsyncSession, sessao: Sessao) -> list[str]:
    return sorted(
        set(
            await db.scalars(
                select(Chamado.tipo).where(
                    Chamado.loja_id == sessao.loja_id,
                    Chamado.sessao_id == sessao.id,
                    Chamado.status == "aberto",
                )
            )
        )
    )


async def criar_chamado(
    db: AsyncSession,
    *,
    ponto: PontoAtendimento,
    sessao: Sessao | None,
    tipo: str,
    motivo: str | None = None,
) -> tuple[Chamado, Sessao, bool]:
    """Devolve (chamado, sessão, criado). Um chamado aberto do mesmo tipo é
    reaproveitado (tocar várias vezes não gera vários chamados)."""
    if sessao is None:
        if tipo == "conta" or ponto.tipo != "mesa":
            raise ErroApi("sessao_nao_encontrada", "Ainda não há pedidos neste ponto.", 409)
        # Cliente sentou e chamou o garçom antes de pedir: abre a mesa.
        sessao = await sessao_para_pedido(db, ponto)
    if sessao.status not in ("aberta", "conta_solicitada"):
        raise ErroApi("sessao_encerrada", "Esta conta já foi encerrada.", 409)
    if tipo == "conta" and sessao.total <= 0:
        raise ErroApi("sessao_sem_consumo", "Ainda não há consumo nesta conta.", 409)

    existente = await chamado_aberto(db, sessao, tipo)
    if existente is not None:
        await db.commit()
        return existente, sessao, False

    chamado = Chamado(loja_id=sessao.loja_id, sessao_id=sessao.id, tipo=tipo, motivo=motivo)
    db.add(chamado)
    if tipo == "conta":
        sessao.status = "conta_solicitada"
    sessao.ultimo_movimento_em = datetime.now(UTC)
    await db.flush()
    registrar(
        db,
        sessao.loja_id,
        "chamado.criado",
        ref_tabela="chamado",
        ref_id=chamado.id,
        dados={"tipo": tipo, **({"motivo": motivo} if motivo else {})},
    )
    await db.commit()
    await publicar(
        sessao.loja_id,
        "chamado.criado",
        chamado_id=chamado.id,
        chamado=tipo,
        sessao_id=sessao.id,
        ponto_id=ponto.id,
        identificador=ponto.identificador,
    )
    return chamado, sessao, True


async def atender_chamado(db: AsyncSession, *, chamado: Chamado, usuario_id: uuid.UUID) -> Chamado:
    if chamado.status == "atendido":
        return chamado
    chamado.status = "atendido"
    chamado.atendido_por = usuario_id
    chamado.atendido_em = datetime.now(UTC)
    registrar(
        db,
        chamado.loja_id,
        "chamado.atendido",
        ref_tabela="chamado",
        ref_id=chamado.id,
        usuario_id=usuario_id,
        dados={"tipo": chamado.tipo},
    )
    ponto_id = await db.scalar(
        select(Sessao.ponto_id).where(
            Sessao.loja_id == chamado.loja_id, Sessao.id == chamado.sessao_id
        )
    )
    # Quem atende a mesa primeiro fica como garçom dela, se ninguém lançou ainda.
    await db.execute(
        update(Sessao)
        .where(
            Sessao.loja_id == chamado.loja_id,
            Sessao.id == chamado.sessao_id,
            Sessao.garcom_id.is_(None),
        )
        .values(garcom_id=usuario_id)
    )
    await db.commit()
    await publicar(
        chamado.loja_id,
        "chamado.atualizado",
        chamado_id=chamado.id,
        chamado=chamado.tipo,
        status="atendido",
        sessao_id=chamado.sessao_id,
        ponto_id=ponto_id,
    )
    return chamado
