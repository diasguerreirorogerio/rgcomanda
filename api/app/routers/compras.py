"""Admin: fornecedores, contas a pagar, compras e sugestão de compra (dono, gerente).

- `/admin/fornecedores`: cadastro.
- `/admin/contas-pagar`: lista (com filtro de vencidas), lançamento avulso,
  pagar e cancelar.
- `/admin/compras`: entrada de vários insumos com custo, que gera a conta a pagar.
- `/admin/estoque/sugestao-compra` (e `.csv`): quanto repor pelo consumo recente.
- `/admin/compras/xml/previa` e `/admin/compras/xml`: importar a NF-e de compra.
"""

import csv
import io
import re
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import ContaPagar, Fornecedor, Loja, NotaCompra
from app.perfis import AREAS
from app.services import compras, estoque, nfe_compra
from app.services.eventos import registrar
from app.services.fidelidade import normalizar_telefone
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin", tags=["admin: compras"])
admin = exigir_perfil(*AREAS["admin"])
MAX_QTD = Decimal("9999999")
MAX_VALOR = Decimal("9999999")


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    assert loja is not None
    return loja


def _texto(v: str | None) -> str | None:
    v = " ".join((v or "").split())
    return v or None


# --- Fornecedores -----------------------------------------------------------------------


class FornecedorEntrada(BaseModel):
    nome: str = Field(min_length=2, max_length=80)
    documento: str | None = Field(default=None, max_length=20)
    telefone: str | None = Field(default=None, max_length=20)
    email: str | None = Field(default=None, max_length=254)
    observacao: str | None = Field(default=None, max_length=300)
    ativo: bool = True

    @field_validator("nome", "observacao")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        return _texto(v)

    @field_validator("documento")
    @classmethod
    def _documento(cls, v: str | None) -> str | None:
        d = re.sub(r"\D", "", v or "")
        if not d:
            return None
        if len(d) not in (11, 14):
            raise ValueError("Informe o CNPJ (14 dígitos) ou o CPF (11 dígitos).")
        return d

    @field_validator("telefone")
    @classmethod
    def _telefone(cls, v: str | None) -> str | None:
        return normalizar_telefone(v) if _texto(v) else None

    @field_validator("email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        v = (v or "").strip().lower()
        if not v:
            return None
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
            raise ValueError("E-mail inválido.")
        return v


async def _salvar_fornecedor(db: AsyncSession) -> None:
    try:
        await db.flush()
    except IntegrityError as erro:
        raise ErroApi("nome_em_uso", "Já existe um fornecedor com esse nome.", 409) from erro


@router.get("/fornecedores")
async def listar_fornecedores(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    linhas = await db.scalars(
        select(Fornecedor)
        .where(Fornecedor.loja_id == ator.loja_id)
        .order_by(Fornecedor.ativo.desc(), func.lower(Fornecedor.nome))
    )
    return [compras.saida_fornecedor(f) for f in linhas]


@router.post("/fornecedores", status_code=201)
async def criar_fornecedor(
    entrada: FornecedorEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    f = Fornecedor(loja_id=ator.loja_id, **entrada.model_dump())
    db.add(f)
    await _salvar_fornecedor(db)
    await db.commit()
    return compras.saida_fornecedor(f)


@router.put("/fornecedores/{fornecedor_id}")
async def atualizar_fornecedor(
    fornecedor_id: uuid.UUID,
    entrada: FornecedorEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    f = await compras.obter_fornecedor(db, ator.loja_id, fornecedor_id)
    for campo, valor in entrada.model_dump().items():
        setattr(f, campo, valor)
    await _salvar_fornecedor(db)
    await db.commit()
    return compras.saida_fornecedor(f)


# --- Contas a pagar ---------------------------------------------------------------------


class ContaEntrada(BaseModel):
    descricao: str = Field(min_length=2, max_length=120)
    fornecedor_id: uuid.UUID | None = None
    documento: str | None = Field(default=None, max_length=60)
    valor: Decimal = Field(gt=0, le=MAX_VALOR, decimal_places=2)
    vencimento: date
    observacao: str | None = Field(default=None, max_length=300)

    @field_validator("descricao", "documento", "observacao")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        return _texto(v)


class Pagamento(BaseModel):
    forma_pagamento: str = Field(min_length=2, max_length=30)
    pago_em: datetime | None = None


@router.get("/contas-pagar")
async def listar_contas(
    status: Literal["aberta", "paga", "cancelada", "vencidas"] | None = Query(default=None),
    fornecedor_id: uuid.UUID | None = Query(default=None),
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    return await compras.listar_contas(
        db, await _loja(db, ator), status=status, fornecedor_id=fornecedor_id, de=de, ate=ate
    )


async def _conta_saida(db: AsyncSession, loja: Loja, conta_id: uuid.UUID) -> dict[str, Any]:
    c = await compras.obter_conta(db, loja.id, conta_id)
    f = await compras.obter_fornecedor(db, loja.id, c.fornecedor_id) if c.fornecedor_id else None
    return {
        **compras.saida_conta(c, f, compras.hoje(loja)),
        "itens": await compras.itens_da_conta(db, loja.id, c.id),
    }


@router.get("/contas-pagar/{conta_id}")
async def ver_conta(
    conta_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return await _conta_saida(db, await _loja(db, ator), conta_id)


@router.post("/contas-pagar", status_code=201)
async def criar_conta(
    entrada: ContaEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    if entrada.fornecedor_id:
        await compras.obter_fornecedor(db, loja.id, entrada.fornecedor_id)
    c = ContaPagar(loja_id=loja.id, criada_por=ator.usuario_id, **entrada.model_dump())
    db.add(c)
    await db.flush()
    registrar(
        db,
        loja.id,
        "conta_pagar.criada",
        ref_tabela="conta_pagar",
        ref_id=c.id,
        usuario_id=ator.usuario_id,
        dados={"valor": str(c.valor)},
    )
    await db.commit()
    return await _conta_saida(db, loja, c.id)


@router.put("/contas-pagar/{conta_id}")
async def editar_conta(
    conta_id: uuid.UUID,
    entrada: ContaEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    c = await compras.obter_conta(db, loja.id, conta_id)
    if c.status != "aberta":
        raise ErroApi("conta_fechada", "Só dá para editar conta em aberto.", 409)
    if entrada.fornecedor_id:
        await compras.obter_fornecedor(db, loja.id, entrada.fornecedor_id)
    for campo, valor in entrada.model_dump().items():
        setattr(c, campo, valor)
    await db.commit()
    return await _conta_saida(db, loja, c.id)


@router.post("/contas-pagar/{conta_id}/pagar")
async def pagar_conta(
    conta_id: uuid.UUID,
    entrada: Pagamento,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    c = await compras.obter_conta(db, loja.id, conta_id)
    if c.status != "aberta":
        raise ErroApi("conta_fechada", "Esta conta não está em aberto.", 409)
    c.status = "paga"
    c.pago_em = entrada.pago_em or datetime.now(UTC)
    c.pago_por = ator.usuario_id
    c.forma_pagamento = _texto(entrada.forma_pagamento)
    registrar(
        db,
        loja.id,
        "conta_pagar.paga",
        ref_tabela="conta_pagar",
        ref_id=c.id,
        usuario_id=ator.usuario_id,
        dados={"valor": str(c.valor), "forma": c.forma_pagamento},
    )
    await db.commit()
    return await _conta_saida(db, loja, c.id)


@router.post("/contas-pagar/{conta_id}/cancelar")
async def cancelar_conta(
    conta_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Cancela a conta (não mexe no estoque: para devolver mercadoria, lance perda)."""
    loja = await _loja(db, ator)
    c = await compras.obter_conta(db, loja.id, conta_id)
    if c.status != "aberta":
        raise ErroApi("conta_fechada", "Esta conta não está em aberto.", 409)
    c.status = "cancelada"
    registrar(
        db,
        loja.id,
        "conta_pagar.cancelada",
        ref_tabela="conta_pagar",
        ref_id=c.id,
        usuario_id=ator.usuario_id,
    )
    await db.commit()
    return await _conta_saida(db, loja, c.id)


# --- Compras ----------------------------------------------------------------------------


class ItemCompra(BaseModel):
    insumo_id: uuid.UUID
    quantidade: Decimal = Field(gt=0, le=MAX_QTD, decimal_places=3)
    custo: Decimal = Field(default=Decimal("0"), ge=0, le=MAX_VALOR, decimal_places=2)
    validade: date | None = None
    lote: str | None = Field(default=None, max_length=30)


class CompraEntrada(BaseModel):
    fornecedor_id: uuid.UUID | None = None
    documento: str | None = Field(default=None, max_length=60)
    itens: list[ItemCompra] = Field(min_length=1, max_length=200)
    vencimento: date | None = None
    pago: bool = False
    forma_pagamento: str | None = Field(default=None, max_length=30)
    observacao: str | None = Field(default=None, max_length=300)

    @field_validator("documento", "forma_pagamento", "observacao")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        return _texto(v)


@router.post("/compras", status_code=201)
async def registrar_compra(
    entrada: CompraEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    if entrada.pago and not entrada.forma_pagamento:
        raise ErroApi("forma_obrigatoria", "Informe como a compra foi paga.", 422)
    conta, insumos, resultados = await compras.registrar_compra(
        db,
        loja,
        fornecedor_id=entrada.fornecedor_id,
        documento=entrada.documento,
        itens=[(i.insumo_id, i.quantidade, i.custo) for i in entrada.itens],
        validades={i.insumo_id: (i.validade, i.lote) for i in entrada.itens if i.validade},
        vencimento=entrada.vencimento,
        pago=entrada.pago,
        forma_pagamento=entrada.forma_pagamento,
        observacao=entrada.observacao,
        usuario_id=ator.usuario_id,
    )
    await db.commit()
    for r in resultados:
        await estoque.avisar(loja.id, r)
    return {
        "conta": await _conta_saida(db, loja, conta.id) if conta else None,
        "insumos": [
            {"id": str(i.id), "nome": i.nome, "saldo": compras.numero(i.saldo)} for i in insumos
        ],
    }


# --- Importar XML da NF-e de compra -----------------------------------------------------


class XmlEntrada(BaseModel):
    xml: str = Field(min_length=20, max_length=nfe_compra.MAX_BYTES)


class ItemXml(BaseModel):
    numero: int = Field(ge=1, le=990)
    # Vazio: o item não entra no estoque (só no valor da conta).
    insumo_id: uuid.UUID | None = None
    fator: Decimal = Field(default=Decimal("1"), gt=0, le=Decimal("100000"), decimal_places=6)


class ImportarXmlEntrada(XmlEntrada):
    itens: list[ItemXml] = Field(max_length=990)
    pago: bool = False
    forma_pagamento: str | None = Field(default=None, max_length=30)

    @field_validator("forma_pagamento")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        return _texto(v)


@router.post("/compras/xml/previa")
async def previa_xml(
    entrada: XmlEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Lê a nota e sugere o insumo de cada item (nada é gravado)."""
    loja = await _loja(db, ator)
    return await nfe_compra.previa(db, loja, nfe_compra.ler_xml(entrada.xml))


@router.post("/compras/xml", status_code=201)
async def importar_xml(
    entrada: ImportarXmlEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    if entrada.pago and not entrada.forma_pagamento:
        raise ErroApi("forma_obrigatoria", "Informe como a compra foi paga.", 422)
    if len({i.numero for i in entrada.itens}) != len(entrada.itens):
        raise ErroApi("item_repetido", "Cada item da nota aparece uma vez.", 422)
    nota = nfe_compra.ler_xml(entrada.xml)
    try:
        registro, contas, resultados = await nfe_compra.importar(
            db,
            loja,
            nota,
            mapeamento=[
                nfe_compra.Mapeamento(i.numero, i.insumo_id, i.fator) for i in entrada.itens
            ],
            pago=entrada.pago,
            forma_pagamento=entrada.forma_pagamento,
            usuario_id=ator.usuario_id,
        )
        await db.commit()
    except IntegrityError as erro:  # mesma nota importada ao mesmo tempo
        raise ErroApi("nota_ja_importada", "Esta nota já foi importada.", 409) from erro
    for r in resultados:
        await estoque.avisar(loja.id, r)
    forn = await db.get(Fornecedor, registro.fornecedor_id) if registro.fornecedor_id else None
    return {
        "nota": nfe_compra.saida_nota(registro, forn.nome if forn else None),
        "contas": [await _conta_saida(db, loja, c.id) for c in contas],
    }


@router.get("/compras/notas")
async def listar_notas(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    linhas = await db.execute(
        select(NotaCompra, Fornecedor.nome)
        .outerjoin(
            Fornecedor,
            (Fornecedor.loja_id == NotaCompra.loja_id)
            & (Fornecedor.id == NotaCompra.fornecedor_id),
        )
        .where(NotaCompra.loja_id == ator.loja_id)
        .order_by(NotaCompra.criado_em.desc())
        .limit(100)
    )
    return [nfe_compra.saida_nota(n, nome) for n, nome in linhas]


# --- Sugestão de compra -----------------------------------------------------------------


@router.get("/estoque/sugestao-compra")
async def sugestao_compra(
    semanas: int = Query(default=4, ge=1, le=26),
    dias: int = Query(default=7, ge=1, le=90),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    return await compras.sugestao(db, await _loja(db, ator), semanas=semanas, dias=dias)


@router.get("/estoque/sugestao-compra.csv")
async def sugestao_compra_csv(
    semanas: int = Query(default=4, ge=1, le=26),
    dias: int = Query(default=7, ge=1, le=90),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    dados = await compras.sugestao(db, await _loja(db, ator), semanas=semanas, dias=dias)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(
        ["fornecedor", "insumo", "unidade", "saldo", "consumo_dia", "sugerido", "custo_estimado"]
    )
    for i in dados["itens"]:
        w.writerow(
            [
                i["fornecedor"] or "",
                i["insumo"],
                i["unidade"],
                i["saldo"].replace(".", ","),
                i["consumo_dia"].replace(".", ","),
                i["sugerido"].replace(".", ","),
                (i["custo_estimado"] or "").replace(".", ","),
            ]
        )
    return Response(
        "\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="sugestao-compra.csv"'},
    )
