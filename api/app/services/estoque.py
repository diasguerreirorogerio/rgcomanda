"""Estoque com ficha técnica: baixa no pedido, estorno no cancelamento,
movimentos manuais e disponibilidade automática dos produtos.

Produtos e opções sem ficha técnica não mexem no estoque: a loja que não usa
o controle não percebe nada.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import (
    FichaTecnica,
    Insumo,
    MovimentoEstoque,
    OpcaoAdicional,
    PedidoItem,
    Produto,
)
from app.services import lotes
from app.services.cardapio import invalidar_cache
from app.services.eventos import publicar

ZERO = Decimal("0")


@dataclass
class Linha:
    """Um item do pedido para a baixa: índice no pedido (para o erro por item)."""

    indice: int
    item_id: uuid.UUID | None
    produto_id: uuid.UUID
    opcao_ids: list[uuid.UUID]
    quantidade: Decimal
    nome: str


@dataclass
class Resultado:
    cardapio_mudou: bool = False
    baixos: list[dict[str, Any]] | None = None


async def _fichas(
    db: AsyncSession, loja_id: uuid.UUID, produto_ids: set, opcao_ids: set
) -> tuple[dict[uuid.UUID, list[FichaTecnica]], dict[uuid.UUID, list[FichaTecnica]]]:
    por_produto: dict[uuid.UUID, list[FichaTecnica]] = defaultdict(list)
    por_opcao: dict[uuid.UUID, list[FichaTecnica]] = defaultdict(list)
    if not produto_ids and not opcao_ids:
        return por_produto, por_opcao
    for f in await db.scalars(
        select(FichaTecnica).where(
            FichaTecnica.loja_id == loja_id,
            (FichaTecnica.produto_id.in_(produto_ids)) | (FichaTecnica.opcao_id.in_(opcao_ids)),
        )
    ):
        if f.produto_id:
            por_produto[f.produto_id].append(f)
        else:
            por_opcao[f.opcao_id].append(f)
    return por_produto, por_opcao


async def _travar(db: AsyncSession, loja_id: uuid.UUID, ids: set) -> dict[uuid.UUID, Insumo]:
    """Trava os insumos (ordem fixa, sem deadlock) para a baixa ser atômica."""
    if not ids:
        return {}
    return {
        i.id: i
        for i in await db.scalars(
            select(Insumo)
            .where(Insumo.loja_id == loja_id, Insumo.id.in_(ids))
            .order_by(Insumo.id)
            .with_for_update()
        )
    }


def _mov(
    insumo: Insumo,
    tipo: str,
    qtd: Decimal,
    *,
    motivo: str | None = None,
    item_id: uuid.UUID | None = None,
    usuario_id: uuid.UUID | None = None,
    custo: Decimal | None = None,
    conta_pagar_id: uuid.UUID | None = None,
) -> MovimentoEstoque:
    insumo.saldo = insumo.saldo + qtd
    return MovimentoEstoque(
        loja_id=insumo.loja_id,
        insumo_id=insumo.id,
        tipo=tipo,
        quantidade=qtd,
        saldo_apos=insumo.saldo,
        motivo=motivo,
        pedido_item_id=item_id,
        usuario_id=usuario_id,
        custo=custo,
        conta_pagar_id=conta_pagar_id,
    )


async def baixar(db: AsyncSession, loja_id: uuid.UUID, linhas: list[Linha]) -> Resultado:
    """Baixa o estoque dos itens do pedido. Falta insumo → erro por item
    (`sem_estoque`) e nada é baixado."""
    produto_ids = {li.produto_id for li in linhas}
    opcao_ids = {o for li in linhas for o in li.opcao_ids}
    por_produto, por_opcao = await _fichas(db, loja_id, produto_ids, opcao_ids)
    consumo: list[tuple[Linha, dict[uuid.UUID, Decimal]]] = []
    for li in linhas:
        uso: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
        for f in por_produto.get(li.produto_id, []):
            uso[f.insumo_id] += f.quantidade * li.quantidade
        for o in li.opcao_ids:
            for f in por_opcao.get(o, []):
                uso[f.insumo_id] += f.quantidade * li.quantidade
        if uso:
            consumo.append((li, uso))
    if not consumo:
        return Resultado()

    insumos = await _travar(db, loja_id, {i for _, uso in consumo for i in uso})
    total: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for _, uso in consumo:
        for i, q in uso.items():
            total[i] += q
    faltando = {
        i for i, q in total.items() if i in insumos and insumos[i].ativo and insumos[i].saldo < q
    }
    if faltando:
        erros = [
            {
                "indice": li.indice,
                "produto_id": str(li.produto_id),
                "erro": "sem_estoque",
                "mensagem": f"{li.nome}: acabou "
                + ", ".join(insumos[i].nome for i in uso if i in faltando).lower()
                + ".",
            }
            for li, uso in consumo
            if faltando & uso.keys()
        ]
        raise ErroApi(
            "itens_invalidos", "Alguns itens do pedido precisam de ajuste.", 409, {"itens": erros}
        )

    antes = {i: ins.saldo for i, ins in insumos.items()}
    for li, uso in consumo:
        for i, q in uso.items():
            ins = insumos.get(i)
            if ins is None or not ins.ativo:
                continue
            db.add(_mov(ins, "baixa", -q, item_id=li.item_id))
            await lotes.consumir(db, ins.id, loja_id, q)
    await db.flush()
    return await _depois_de_mudar(db, loja_id, insumos.values(), antes)


async def estornar_itens(
    db: AsyncSession, loja_id: uuid.UUID, itens: list[PedidoItem]
) -> Resultado:
    """Devolve ao estoque o que os itens cancelados baixaram (pelo registro da
    baixa, não pela ficha atual)."""
    ids = [i.id for i in itens]
    if not ids:
        return Resultado()
    linhas = (
        await db.execute(
            select(
                MovimentoEstoque.pedido_item_id,
                MovimentoEstoque.insumo_id,
                func.sum(MovimentoEstoque.quantidade),
            )
            .where(
                MovimentoEstoque.loja_id == loja_id,
                MovimentoEstoque.pedido_item_id.in_(ids),
                MovimentoEstoque.tipo.in_(("baixa", "estorno")),
            )
            .group_by(MovimentoEstoque.pedido_item_id, MovimentoEstoque.insumo_id)
        )
    ).all()
    pendentes = [(item, ins, -q) for item, ins, q in linhas if q < 0]
    if not pendentes:
        return Resultado()
    insumos = await _travar(db, loja_id, {ins for _, ins, _ in pendentes})
    antes = {i: ins.saldo for i, ins in insumos.items()}
    for item_id, ins_id, q in pendentes:
        if ins_id in insumos:
            db.add(_mov(insumos[ins_id], "estorno", q, item_id=item_id, motivo="Item cancelado"))
    await db.flush()
    return await _depois_de_mudar(db, loja_id, insumos.values(), antes)


async def movimentar(
    db: AsyncSession,
    *,
    loja_id: uuid.UUID,
    insumo_id: uuid.UUID,
    tipo: str,
    quantidade: Decimal,
    motivo: str | None,
    usuario_id: uuid.UUID,
    custo: Decimal | None = None,
    conta_pagar_id: uuid.UUID | None = None,
    validade: date | None = None,
    lote: str | None = None,
) -> tuple[Insumo, Resultado]:
    """Entrada (compra), perda ou contagem (saldo passa a ser o contado).
    Na entrada, `custo` é o valor pago pela quantidade e atualiza o último custo;
    com `validade`, a entrada vira um lote (ver `services/lotes.py`)."""
    insumos = await _travar(db, loja_id, {insumo_id})
    ins = insumos.get(insumo_id)
    if ins is None:
        raise ErroApi("nao_encontrado", "Insumo não encontrado.", 404)
    antes = {ins.id: ins.saldo}
    if tipo == "entrada":
        delta = quantidade
    elif tipo == "perda":
        delta = -quantidade
    else:  # contagem
        delta = quantidade - ins.saldo
    if tipo == "entrada" and custo is not None and quantidade > 0:
        ins.ultimo_custo = (custo / quantidade).quantize(Decimal("0.0001"))
    db.add(
        _mov(
            ins,
            tipo,
            delta,
            motivo=motivo,
            usuario_id=usuario_id,
            custo=custo if tipo == "entrada" else None,
            conta_pagar_id=conta_pagar_id,
        )
    )
    if tipo == "entrada" and validade is not None:
        lotes.criar(
            db, ins, quantidade=quantidade, validade=validade, codigo=lote, usuario_id=usuario_id
        )
    elif tipo == "perda":
        await lotes.consumir(db, ins.id, loja_id, quantidade)
    await db.flush()
    if tipo == "contagem":
        await lotes.ajustar_ao_saldo(db, ins)
        await db.flush()
    return ins, await _depois_de_mudar(db, loja_id, [ins], antes)


async def _depois_de_mudar(
    db: AsyncSession, loja_id: uuid.UUID, insumos: Any, antes: dict[uuid.UUID, Decimal]
) -> Resultado:
    lista = list(insumos)
    baixos = [
        {"insumo_id": str(i.id), "nome": i.nome, "saldo": str(i.saldo), "unidade": i.unidade}
        for i in lista
        if i.ativo
        and i.estoque_minimo > 0
        and i.saldo <= i.estoque_minimo
        and antes.get(i.id, i.saldo) > i.estoque_minimo
    ]
    mudou = await atualizar_disponibilidade(db, loja_id, {i.id for i in lista})
    return Resultado(cardapio_mudou=mudou, baixos=baixos)


async def atualizar_disponibilidade(
    db: AsyncSession, loja_id: uuid.UUID, insumo_ids: set | None = None
) -> bool:
    """Produto/opção cuja ficha não cabe no saldo fica indisponível
    (`esgotado_auto`); volta sozinho quando o estoque é reposto. Indisponível
    marcado à mão pela loja não é tocado. Devolve se o cardápio mudou."""
    filtro = [FichaTecnica.loja_id == loja_id]
    if insumo_ids is not None:
        if not insumo_ids:
            return False
        afetados = select(FichaTecnica.produto_id, FichaTecnica.opcao_id).where(
            FichaTecnica.loja_id == loja_id, FichaTecnica.insumo_id.in_(insumo_ids)
        )
        linhas = (await db.execute(afetados)).all()
        produtos = {p for p, _ in linhas if p}
        opcoes = {o for _, o in linhas if o}
        filtro.append((FichaTecnica.produto_id.in_(produtos)) | (FichaTecnica.opcao_id.in_(opcoes)))
    fichas = (
        await db.execute(
            select(FichaTecnica.produto_id, FichaTecnica.opcao_id, FichaTecnica.quantidade, Insumo)
            .join(
                Insumo,
                (Insumo.loja_id == FichaTecnica.loja_id) & (Insumo.id == FichaTecnica.insumo_id),
            )
            .where(*filtro)
        )
    ).all()
    falta_p: dict[uuid.UUID, bool] = defaultdict(bool)
    falta_o: dict[uuid.UUID, bool] = defaultdict(bool)
    for p, o, q, ins in fichas:
        acabou = ins.ativo and ins.saldo < q
        if p:
            falta_p[p] |= acabou
        else:
            falta_o[o] |= acabou
    mudou = False
    for modelo, faltas in ((Produto, falta_p), (OpcaoAdicional, falta_o)):
        if not faltas:
            continue
        for obj in await db.scalars(
            select(modelo).where(modelo.loja_id == loja_id, modelo.id.in_(faltas.keys()))
        ):
            if faltas[obj.id] and obj.disponivel:
                obj.disponivel, obj.esgotado_auto = False, True
                mudou = True
            elif not faltas[obj.id] and obj.esgotado_auto:
                obj.disponivel, obj.esgotado_auto = True, False
                mudou = True
    return mudou


async def avisar(loja_id: uuid.UUID, r: Resultado) -> None:
    """Depois do commit: limpa o cache do cardápio e avisa a equipe do estoque baixo."""
    if r.cardapio_mudou:
        await invalidar_cache(loja_id)
    for b in r.baixos or []:
        await publicar(loja_id, "estoque.baixo", **b)
