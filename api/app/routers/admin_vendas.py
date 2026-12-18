"""Admin: promoções, cupons, combos e avaliações dos clientes."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Categoria, Cupom, Loja, Produto, Promocao
from app.perfis import AREAS
from app.schemas.cardapio import HorarioDisponivel
from app.schemas.comum import Dinheiro
from app.services import avaliacoes, cardapio, combos, promocoes, relatorios
from app.services.eventos import registrar
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin", tags=["admin: vendas"])

admin = exigir_perfil(*AREAS["admin"])


# --- Promoções ------------------------------------------------------------------------


class PromocaoEntrada(BaseModel):
    nome: str = Field(min_length=2, max_length=80)
    tipo: Literal["percentual", "preco_fixo"]
    valor: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    produtos: list[uuid.UUID] = Field(default_factory=list, max_length=500)
    categorias: list[uuid.UUID] = Field(default_factory=list, max_length=100)
    horario: HorarioDisponivel | None = None
    valida_de: datetime | None = None
    valida_ate: datetime | None = None
    ativo: bool = True

    @model_validator(mode="after")
    def _coerente(self) -> "PromocaoEntrada":
        if self.tipo == "percentual" and self.valor >= 100:
            raise ValueError("o percentual precisa ser menor que 100")
        if not self.produtos and not self.categorias:
            raise ValueError("escolha ao menos um produto ou uma categoria")
        if self.valida_de and self.valida_ate and self.valida_ate <= self.valida_de:
            raise ValueError("o fim precisa ser depois do início")
        return self


def _promo_saida(p: Promocao) -> dict[str, Any]:
    return {**promocoes.promocao_dict(p), "ativo": p.ativo}


async def _conferir_alvos(db: AsyncSession, loja_id: uuid.UUID, e: PromocaoEntrada) -> None:
    if e.produtos:
        achados = await db.scalar(
            select(func.count())
            .select_from(Produto)
            .where(Produto.loja_id == loja_id, Produto.id.in_(e.produtos))
        )
        if achados != len(set(e.produtos)):
            raise ErroApi("produto_invalido", "Algum produto não existe nesta loja.", 422)
    if e.categorias:
        achadas = await db.scalar(
            select(func.count())
            .select_from(Categoria)
            .where(Categoria.loja_id == loja_id, Categoria.id.in_(e.categorias))
        )
        if achadas != len(set(e.categorias)):
            raise ErroApi("categoria_invalida", "Alguma categoria não existe nesta loja.", 422)


def _aplicar_promo(p: Promocao, e: PromocaoEntrada) -> None:
    p.nome = e.nome.strip()
    p.tipo = e.tipo
    p.valor = e.valor
    p.produtos = [str(x) for x in dict.fromkeys(e.produtos)]
    p.categorias = [str(x) for x in dict.fromkeys(e.categorias)]
    p.horario = e.horario.model_dump(exclude_none=True) if e.horario else None
    p.valida_de = e.valida_de
    p.valida_ate = e.valida_ate
    p.ativo = e.ativo


@router.get("/promocoes")
async def listar_promocoes(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    itens = await db.scalars(
        select(Promocao).where(Promocao.loja_id == ator.loja_id).order_by(Promocao.criado_em)
    )
    return [_promo_saida(p) for p in itens]


@router.post("/promocoes", status_code=201)
async def criar_promocao(
    entrada: PromocaoEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    await _conferir_alvos(db, ator.loja_id, entrada)
    p = Promocao(loja_id=ator.loja_id)
    _aplicar_promo(p, entrada)
    db.add(p)
    await db.flush()
    registrar(
        db,
        ator.loja_id,
        "promocao.criada",
        ref_tabela="promocao",
        ref_id=p.id,
        usuario_id=ator.usuario_id,
        dados={"nome": p.nome},
    )
    await db.commit()
    await cardapio.invalidar_cache(ator.loja_id)
    return _promo_saida(p)


async def _promo(db: AsyncSession, loja_id: uuid.UUID, promo_id: uuid.UUID) -> Promocao:
    p = await db.scalar(
        select(Promocao).where(Promocao.loja_id == loja_id, Promocao.id == promo_id)
    )
    if p is None:
        raise ErroApi("nao_encontrado", "Promoção não encontrada.", 404)
    return p


@router.put("/promocoes/{promo_id}")
async def editar_promocao(
    promo_id: uuid.UUID,
    entrada: PromocaoEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    p = await _promo(db, ator.loja_id, promo_id)
    await _conferir_alvos(db, ator.loja_id, entrada)
    _aplicar_promo(p, entrada)
    registrar(
        db,
        ator.loja_id,
        "promocao.editada",
        ref_tabela="promocao",
        ref_id=p.id,
        usuario_id=ator.usuario_id,
        dados={"nome": p.nome, "ativo": p.ativo},
    )
    await db.commit()
    await cardapio.invalidar_cache(ator.loja_id)
    return _promo_saida(p)


@router.delete("/promocoes/{promo_id}", status_code=204)
async def apagar_promocao(
    promo_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    p = await _promo(db, ator.loja_id, promo_id)
    registrar(
        db,
        ator.loja_id,
        "promocao.apagada",
        ref_tabela="promocao",
        ref_id=p.id,
        usuario_id=ator.usuario_id,
        dados={"nome": p.nome},
    )
    await db.delete(p)
    await db.commit()
    await cardapio.invalidar_cache(ator.loja_id)
    return Response(status_code=204)


# --- Cupons ---------------------------------------------------------------------------


class CupomEntrada(BaseModel):
    codigo: str = Field(min_length=3, max_length=30)
    descricao: str | None = Field(default=None, max_length=120)
    tipo: Literal["percentual", "valor"]
    valor: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    pedido_minimo: Dinheiro = Decimal("0.00")
    valido_ate: datetime | None = None
    limite_usos: int | None = Field(default=None, ge=1)
    ativo: bool = True

    @field_validator("codigo")
    @classmethod
    def _codigo(cls, v: str) -> str:
        v = promocoes.normalizar_codigo(v)
        if not v.isalnum():
            raise ValueError("use só letras e números")
        return v

    @model_validator(mode="after")
    def _coerente(self) -> "CupomEntrada":
        if self.tipo == "percentual" and self.valor > 100:
            raise ValueError("o percentual vai até 100")
        return self


def _cupom_saida(c: Cupom) -> dict[str, Any]:
    return {
        "id": str(c.id),
        "codigo": c.codigo,
        "descricao": c.descricao,
        "tipo": c.tipo,
        "valor": str(c.valor),
        "pedido_minimo": str(c.pedido_minimo),
        "valido_ate": c.valido_ate.isoformat() if c.valido_ate else None,
        "limite_usos": c.limite_usos,
        "usos": c.usos,
        "ativo": c.ativo,
    }


def _aplicar_cupom(c: Cupom, e: CupomEntrada) -> None:
    c.codigo = e.codigo
    c.descricao = e.descricao
    c.tipo = e.tipo
    c.valor = e.valor
    c.pedido_minimo = e.pedido_minimo
    c.valido_ate = e.valido_ate
    c.limite_usos = e.limite_usos
    c.ativo = e.ativo


async def _salvar_cupom(db: AsyncSession) -> None:
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise ErroApi("cupom_repetido", "Já existe um cupom com este código.", 409) from exc


@router.get("/cupons")
async def listar_cupons(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    itens = await db.scalars(
        select(Cupom).where(Cupom.loja_id == ator.loja_id).order_by(Cupom.criado_em.desc())
    )
    return [_cupom_saida(c) for c in itens]


@router.post("/cupons", status_code=201)
async def criar_cupom(
    entrada: CupomEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    c = Cupom(loja_id=ator.loja_id)
    _aplicar_cupom(c, entrada)
    db.add(c)
    await _salvar_cupom(db)
    registrar(
        db,
        ator.loja_id,
        "cupom.criado",
        ref_tabela="cupom",
        ref_id=c.id,
        usuario_id=ator.usuario_id,
        dados={"codigo": c.codigo},
    )
    await db.commit()
    return _cupom_saida(c)


async def _cupom(db: AsyncSession, loja_id: uuid.UUID, cupom_id: uuid.UUID) -> Cupom:
    c = await db.scalar(select(Cupom).where(Cupom.loja_id == loja_id, Cupom.id == cupom_id))
    if c is None:
        raise ErroApi("nao_encontrado", "Cupom não encontrado.", 404)
    return c


@router.put("/cupons/{cupom_id}")
async def editar_cupom(
    cupom_id: uuid.UUID,
    entrada: CupomEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    c = await _cupom(db, ator.loja_id, cupom_id)
    _aplicar_cupom(c, entrada)
    await _salvar_cupom(db)
    registrar(
        db,
        ator.loja_id,
        "cupom.editado",
        ref_tabela="cupom",
        ref_id=c.id,
        usuario_id=ator.usuario_id,
        dados={"codigo": c.codigo, "ativo": c.ativo},
    )
    await db.commit()
    return _cupom_saida(c)


@router.delete("/cupons/{cupom_id}", status_code=204)
async def apagar_cupom(
    cupom_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    """Cupom já usado não some (as contas guardam o código): só desativa."""
    c = await _cupom(db, ator.loja_id, cupom_id)
    if c.usos:
        c.ativo = False
    else:
        await db.delete(c)
    registrar(
        db,
        ator.loja_id,
        "cupom.apagado",
        ref_tabela="cupom",
        ref_id=c.id,
        usuario_id=ator.usuario_id,
        dados={"codigo": c.codigo},
    )
    await db.commit()
    return Response(status_code=204)


# --- Combos ---------------------------------------------------------------------------


class ParteCombo(BaseModel):
    produto_id: uuid.UUID
    quantidade: Decimal = Field(default=Decimal("1"), gt=0, le=99, max_digits=12, decimal_places=3)


class ComboEntrada(BaseModel):
    itens: list[ParteCombo] = Field(max_length=20)


def _combo_saida(produto: Produto, partes: list[tuple[Produto, Decimal]]) -> dict[str, Any]:
    return {"produto_id": str(produto.id), "itens": combos.snapshot(partes)}


async def _produto(db: AsyncSession, loja_id: uuid.UUID, produto_id: uuid.UUID) -> Produto:
    p = await db.scalar(select(Produto).where(Produto.loja_id == loja_id, Produto.id == produto_id))
    if p is None:
        raise ErroApi("nao_encontrado", "Produto não encontrado.", 404)
    return p


@router.get("/combos")
async def listar_combos(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    partes = await combos.componentes(db, ator.loja_id)
    if not partes:
        return []
    produtos = {
        p.id: p
        for p in await db.scalars(
            select(Produto).where(Produto.loja_id == ator.loja_id, Produto.id.in_(partes))
        )
    }
    return [
        {
            **_combo_saida(produtos[cid], lista),
            "nome": produtos[cid].nome,
            "preco": str(produtos[cid].preco),
        }
        for cid, lista in partes.items()
    ]


@router.get("/produtos/{produto_id}/combo")
async def ver_combo(
    produto_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    produto = await _produto(db, ator.loja_id, produto_id)
    partes = await combos.componentes(db, ator.loja_id, {produto.id})
    return _combo_saida(produto, partes.get(produto.id, []))


@router.put("/produtos/{produto_id}/combo")
async def definir_combo(
    produto_id: uuid.UUID,
    entrada: ComboEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Lista do que vem no combo. Lista vazia: o produto volta a ser comum."""
    produto = await _produto(db, ator.loja_id, produto_id)
    partes = await combos.definir(
        db, ator.loja_id, produto, [(i.produto_id, i.quantidade) for i in entrada.itens]
    )
    registrar(
        db,
        ator.loja_id,
        "combo.definido",
        ref_tabela="produto",
        ref_id=produto.id,
        usuario_id=ator.usuario_id,
        dados={"itens": combos.snapshot(partes)},
    )
    await db.commit()
    await cardapio.invalidar_cache(ator.loja_id)
    return _combo_saida(produto, partes)


# --- Avaliações -----------------------------------------------------------------------


@router.get("/avaliacoes")
async def ver_avaliacoes(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    nota: int | None = Query(default=None, ge=1, le=5),
    limite: int = Query(default=100, ge=1, le=500),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Resumo (média e quantas de cada nota) e a lista, mais recentes primeiro."""
    fuso = await db.scalar(select(Loja.fuso).where(Loja.id == ator.loja_id))
    p = relatorios.periodo(de, ate, fuso or "America/Sao_Paulo")
    return {
        "de": p.de.isoformat(),
        "ate": p.ate.isoformat(),
        "resumo": await avaliacoes.resumo(db, ator.loja_id, p.inicio, p.fim),
        "avaliacoes": await avaliacoes.listar(db, ator.loja_id, p.inicio, p.fim, nota, limite),
    }
