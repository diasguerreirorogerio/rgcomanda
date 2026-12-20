"""Admin: estoque com ficha técnica (dono, gerente).

Insumos com saldo e mínimo, entradas de mercadoria, perdas e contagem,
histórico de movimentos e a ficha técnica de produtos e opções.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import (
    FichaTecnica,
    Insumo,
    Loja,
    LoteInsumo,
    MovimentoEstoque,
    OpcaoAdicional,
    Produto,
    Usuario,
)
from app.models.estoque import UNIDADES_INSUMO
from app.perfis import AREAS
from app.services import estoque, lotes
from app.services.eventos import registrar
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin/estoque", tags=["admin: estoque"])
admin = exigir_perfil(*AREAS["admin"])

Quantidade = Decimal
MAX = Decimal("9999999")


def _q(v: Decimal) -> str:
    """Quantidade sem zeros à direita: 2.500 → "2.5", 3.000 → "3"."""
    t = f"{v.quantize(Decimal('0.001')):f}"
    return t.rstrip("0").rstrip(".") if "." in t else t


class InsumoEntrada(BaseModel):
    nome: str = Field(min_length=2, max_length=80)
    unidade: Literal[UNIDADES_INSUMO] = "un"  # type: ignore[valid-type]
    estoque_minimo: Quantidade = Field(default=Decimal("0"), ge=0, le=MAX, decimal_places=3)
    ativo: bool = True

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        return " ".join(v.split())


class InsumoAtualizar(BaseModel):
    nome: str | None = Field(default=None, min_length=2, max_length=80)
    unidade: Literal[UNIDADES_INSUMO] | None = None  # type: ignore[valid-type]
    estoque_minimo: Quantidade | None = Field(default=None, ge=0, le=MAX, decimal_places=3)
    ativo: bool | None = None


class MovimentoEntrada(BaseModel):
    tipo: Literal["entrada", "perda", "contagem"]
    quantidade: Quantidade = Field(ge=0, le=MAX, decimal_places=3)
    motivo: str | None = Field(default=None, max_length=200)
    # Só na entrada: vira um lote com validade (o primeiro que vence sai primeiro).
    validade: date | None = None
    lote: str | None = Field(default=None, max_length=30)


class FichaLinha(BaseModel):
    insumo_id: uuid.UUID
    quantidade: Quantidade = Field(gt=0, le=Decimal("99999"), decimal_places=3)


def _insumo_saida(i: Insumo) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "nome": i.nome,
        "unidade": i.unidade,
        "saldo": _q(i.saldo),
        "estoque_minimo": _q(i.estoque_minimo),
        "baixo": i.ativo and i.estoque_minimo > 0 and i.saldo <= i.estoque_minimo,
        "ativo": i.ativo,
        "fornecedor_id": str(i.fornecedor_id) if i.fornecedor_id else None,
        "ultimo_custo": str(i.ultimo_custo) if i.ultimo_custo is not None else None,
    }


async def _insumo(db: AsyncSession, loja_id: uuid.UUID, id_: uuid.UUID) -> Insumo:
    i = await db.scalar(select(Insumo).where(Insumo.loja_id == loja_id, Insumo.id == id_))
    if i is None:
        raise ErroApi("nao_encontrado", "Insumo não encontrado.", 404)
    return i


def _duplicado(nome: str) -> ErroApi:
    return ErroApi("insumo_duplicado", f"Já existe um insumo chamado “{nome}”.", 409)


# --- Insumos ---------------------------------------------------------------------------


@router.get("/insumos")
async def listar_insumos(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    insumos = await db.scalars(
        select(Insumo).where(Insumo.loja_id == ator.loja_id).order_by(Insumo.nome)
    )
    usados = set(
        await db.scalars(
            select(FichaTecnica.insumo_id).where(FichaTecnica.loja_id == ator.loja_id).distinct()
        )
    )
    return [{**_insumo_saida(i), "em_uso": i.id in usados} for i in insumos]


@router.post("/insumos", status_code=201)
async def criar_insumo(
    dados: InsumoEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    i = Insumo(loja_id=ator.loja_id, **dados.model_dump())
    db.add(i)
    try:
        await db.commit()
    except IntegrityError as e:
        raise _duplicado(dados.nome) from e
    return _insumo_saida(i)


@router.patch("/insumos/{insumo_id}")
async def atualizar_insumo(
    insumo_id: uuid.UUID,
    dados: InsumoAtualizar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    i = await _insumo(db, ator.loja_id, insumo_id)
    for campo, valor in dados.model_dump(exclude_unset=True).items():
        if valor is not None:
            setattr(i, campo, " ".join(valor.split()) if campo == "nome" else valor)
    try:
        await db.flush()
    except IntegrityError as e:
        raise _duplicado(dados.nome or i.nome) from e
    # Desativar um insumo libera os produtos que esperavam por ele.
    r = estoque.Resultado(
        cardapio_mudou=await estoque.atualizar_disponibilidade(db, ator.loja_id, {i.id})
    )
    await db.commit()
    await estoque.avisar(ator.loja_id, r)
    return _insumo_saida(i)


@router.delete("/insumos/{insumo_id}", status_code=204)
async def excluir_insumo(
    insumo_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    i = await _insumo(db, ator.loja_id, insumo_id)
    teve_movimento = await db.scalar(
        select(
            exists().where(
                MovimentoEstoque.loja_id == ator.loja_id, MovimentoEstoque.insumo_id == i.id
            )
        )
    )
    if teve_movimento:
        raise ErroApi(
            "insumo_com_historico",
            "Este insumo já tem movimentos. Desative-o em vez de excluir.",
            409,
        )
    await db.delete(i)
    await db.flush()
    r = estoque.Resultado(cardapio_mudou=await estoque.atualizar_disponibilidade(db, ator.loja_id))
    await db.commit()
    await estoque.avisar(ator.loja_id, r)
    return Response(status_code=204)


# --- Movimentos ------------------------------------------------------------------------


@router.post("/insumos/{insumo_id}/movimentos", status_code=201)
async def movimentar(
    insumo_id: uuid.UUID,
    dados: MovimentoEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    if dados.tipo != "contagem" and dados.quantidade == 0:
        raise ErroApi("quantidade_invalida", "Informe uma quantidade maior que zero.", 422)
    if dados.tipo == "perda" and not (dados.motivo or "").strip():
        raise ErroApi("motivo_obrigatorio", "Informe o motivo da perda.", 422)
    ins, r = await estoque.movimentar(
        db,
        loja_id=ator.loja_id,
        insumo_id=insumo_id,
        tipo=dados.tipo,
        quantidade=dados.quantidade,
        motivo=(dados.motivo or "").strip() or None,
        usuario_id=ator.usuario_id,
        validade=dados.validade if dados.tipo == "entrada" else None,
        lote=dados.lote,
    )
    registrar(
        db,
        ator.loja_id,
        f"estoque.{dados.tipo}",
        ref_tabela="insumo",
        ref_id=ins.id,
        usuario_id=ator.usuario_id,
        dados={"quantidade": str(dados.quantidade), "saldo": str(ins.saldo)},
    )
    await db.commit()
    await estoque.avisar(ator.loja_id, r)
    return _insumo_saida(ins)


@router.get("/movimentos")
async def listar_movimentos(
    insumo_id: uuid.UUID | None = None,
    limite: int = Query(default=100, ge=1, le=500),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> list[dict[str, Any]]:
    consulta = (
        select(MovimentoEstoque, Insumo.nome, Insumo.unidade, Usuario.nome)
        .join(
            Insumo,
            (Insumo.loja_id == MovimentoEstoque.loja_id)
            & (Insumo.id == MovimentoEstoque.insumo_id),
        )
        .outerjoin(Usuario, Usuario.id == MovimentoEstoque.usuario_id)
        .where(MovimentoEstoque.loja_id == ator.loja_id)
        .order_by(MovimentoEstoque.criado_em.desc())
        .limit(limite)
    )
    if insumo_id:
        consulta = consulta.where(MovimentoEstoque.insumo_id == insumo_id)
    return [
        {
            "id": str(m.id),
            "insumo_id": str(m.insumo_id),
            "insumo": nome,
            "unidade": unidade,
            "tipo": m.tipo,
            "quantidade": _q(m.quantidade),
            "saldo_apos": _q(m.saldo_apos),
            "motivo": m.motivo,
            "usuario": usuario,
            "criado_em": m.criado_em.isoformat(),
        }
        for m, nome, unidade, usuario in (await db.execute(consulta)).all()
    ]


# --- Ficha técnica -------------------------------------------------------------------


async def _ficha(
    db: AsyncSession, loja_id: uuid.UUID, coluna: Any, alvo: uuid.UUID
) -> list[dict[str, Any]]:
    linhas = (
        await db.execute(
            select(FichaTecnica, Insumo)
            .join(
                Insumo,
                (Insumo.loja_id == FichaTecnica.loja_id) & (Insumo.id == FichaTecnica.insumo_id),
            )
            .where(FichaTecnica.loja_id == loja_id, coluna == alvo)
            .order_by(Insumo.nome)
        )
    ).all()
    return [
        {
            "insumo_id": str(i.id),
            "nome": i.nome,
            "unidade": i.unidade,
            "quantidade": _q(f.quantidade),
            "saldo": _q(i.saldo),
        }
        for f, i in linhas
    ]


async def _salvar_ficha(
    db: AsyncSession, loja_id: uuid.UUID, campo: str, alvo: uuid.UUID, linhas: list[FichaLinha]
) -> None:
    ids = [li.insumo_id for li in linhas]
    if len(ids) != len(set(ids)):
        raise ErroApi("insumo_repetido", "Cada insumo entra uma vez na ficha.", 422)
    if ids:
        achados = set(
            await db.scalars(select(Insumo.id).where(Insumo.loja_id == loja_id, Insumo.id.in_(ids)))
        )
        if achados != set(ids):
            raise ErroApi("nao_encontrado", "Insumo não encontrado.", 404)
    coluna = getattr(FichaTecnica, campo)
    await db.execute(delete(FichaTecnica).where(FichaTecnica.loja_id == loja_id, coluna == alvo))
    db.add_all(
        FichaTecnica(
            loja_id=loja_id, insumo_id=li.insumo_id, quantidade=li.quantidade, **{campo: alvo}
        )
        for li in linhas
    )
    await db.flush()


@router.get("/fichas")
async def resumo_fichas(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, list[str]]:
    """Quais produtos e opções têm ficha técnica (para marcar na lista)."""
    linhas = (
        await db.execute(
            select(FichaTecnica.produto_id, FichaTecnica.opcao_id)
            .where(FichaTecnica.loja_id == ator.loja_id)
            .distinct()
        )
    ).all()
    return {
        "produtos": sorted({str(p) for p, _ in linhas if p}),
        "opcoes": sorted({str(o) for _, o in linhas if o}),
    }


@router.get("/produtos/{produto_id}/ficha")
async def ver_ficha_produto(
    produto_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    return await _ficha(db, ator.loja_id, FichaTecnica.produto_id, produto_id)


@router.put("/produtos/{produto_id}/ficha")
async def salvar_ficha_produto(
    produto_id: uuid.UUID,
    linhas: list[FichaLinha],
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> list[dict[str, Any]]:
    if not await db.scalar(
        select(exists().where(Produto.loja_id == ator.loja_id, Produto.id == produto_id))
    ):
        raise ErroApi("nao_encontrado", "Produto não encontrado.", 404)
    await _salvar_ficha(db, ator.loja_id, "produto_id", produto_id, linhas)
    r = estoque.Resultado(cardapio_mudou=await estoque.atualizar_disponibilidade(db, ator.loja_id))
    await db.commit()
    await estoque.avisar(ator.loja_id, r)
    return await _ficha(db, ator.loja_id, FichaTecnica.produto_id, produto_id)


@router.get("/opcoes/{opcao_id}/ficha")
async def ver_ficha_opcao(
    opcao_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    return await _ficha(db, ator.loja_id, FichaTecnica.opcao_id, opcao_id)


@router.put("/opcoes/{opcao_id}/ficha")
async def salvar_ficha_opcao(
    opcao_id: uuid.UUID,
    linhas: list[FichaLinha],
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> list[dict[str, Any]]:
    if not await db.scalar(
        select(
            exists().where(OpcaoAdicional.loja_id == ator.loja_id, OpcaoAdicional.id == opcao_id)
        )
    ):
        raise ErroApi("nao_encontrado", "Opção não encontrada.", 404)
    await _salvar_ficha(db, ator.loja_id, "opcao_id", opcao_id, linhas)
    r = estoque.Resultado(cardapio_mudou=await estoque.atualizar_disponibilidade(db, ator.loja_id))
    await db.commit()
    await estoque.avisar(ator.loja_id, r)
    return await _ficha(db, ator.loja_id, FichaTecnica.opcao_id, opcao_id)


# --- Validade e lotes ------------------------------------------------------------------


class ConfigValidade(BaseModel):
    aviso_validade_dias: int = Field(ge=0, le=60)


@router.get("/validades")
async def validades(
    dias: int | None = Query(default=None, ge=0, le=60),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Lotes com saldo vencidos ou que vencem em até `dias` (padrão: o aviso da loja)."""
    loja = await db.get(Loja, ator.loja_id)
    linhas = await lotes.vencendo(db, loja, dias)
    dia = lotes.hoje(loja)
    return {
        "aviso_validade_dias": lotes.aviso_dias(loja),
        "lotes": [lotes.saida(lote, ins, dia) for lote, ins in linhas],
    }


@router.put("/validades/config")
async def salvar_config_validade(
    entrada: ConfigValidade, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await db.scalar(select(Loja).where(Loja.id == ator.loja_id).with_for_update())
    atual = (loja.config or {}).get("estoque") or {}
    loja.config = {
        **(loja.config or {}),
        "estoque": {**atual, "aviso_validade_dias": entrada.aviso_validade_dias},
    }
    await db.commit()
    return {"aviso_validade_dias": entrada.aviso_validade_dias}


@router.get("/insumos/{insumo_id}/lotes")
async def lotes_do_insumo(
    insumo_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    ins = await _insumo(db, ator.loja_id, insumo_id)
    loja = await db.get(Loja, ator.loja_id)
    dia = lotes.hoje(loja)
    return [lotes.saida(lote, ins, dia) for lote in await lotes.do_insumo(db, ins.loja_id, ins.id)]


@router.post("/lotes/{lote_id}/descartar")
async def descartar_lote(
    lote_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Joga fora o que sobrou do lote: lança a perda no insumo e zera o lote."""
    lote = await db.scalar(
        select(LoteInsumo)
        .where(LoteInsumo.loja_id == ator.loja_id, LoteInsumo.id == lote_id)
        .with_for_update()
    )
    if lote is None:
        raise ErroApi("nao_encontrado", "Lote não encontrado.", 404)
    if lote.saldo <= 0:
        raise ErroApi("lote_vazio", "Este lote já não tem saldo.", 409)
    sobra = lote.saldo
    codigo = f" {lote.codigo}" if lote.codigo else ""
    insumos = await estoque._travar(db, ator.loja_id, {lote.insumo_id})
    ins = insumos[lote.insumo_id]
    antes = {ins.id: ins.saldo}
    lote.saldo = Decimal("0")
    lote.descartado_em = datetime.now(UTC)
    db.add(
        estoque._mov(
            ins,
            "perda",
            -sobra,
            motivo=f"Descarte do lote{codigo} (validade {lote.validade:%d/%m/%Y})"[:200],
            usuario_id=ator.usuario_id,
        )
    )
    await db.flush()
    r = await estoque._depois_de_mudar(db, ator.loja_id, [ins], antes)
    registrar(
        db,
        ator.loja_id,
        "estoque.descarte_lote",
        ref_tabela="lote_insumo",
        ref_id=lote.id,
        usuario_id=ator.usuario_id,
        dados={"quantidade": str(sobra), "insumo_id": str(ins.id)},
    )
    await db.commit()
    await estoque.avisar(ator.loja_id, r)
    loja = await db.get(Loja, ator.loja_id)
    return lotes.saida(lote, ins, lotes.hoje(loja))
