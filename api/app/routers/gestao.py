"""Gestão (dono e gerente): custo e margem, previsão de vendas, conferência de
cartões e repasses, rodízios e o relatório de ponto da equipe.

- `/admin/margem` (e `.csv`): preço, custo pela ficha técnica, margem e CMV.
- `/admin/previsao` (e `.csv`): quanto produzir num dia pelo histórico.
- `/admin/conferencia`: taxas e prazos, previsto × recebido, repasses.
- `/admin/rodizios`: cadastro dos rodízios (preço por pessoa e categorias).
- `/admin/ponto`: horas da equipe, ajuste e cancelamento de marcação.
"""

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, RepasseRecebido, Rodizio
from app.perfis import AREAS
from app.schemas.comum import Dinheiro
from app.services import conferencia, margem, ponto, previsao, relatorios, resultado
from app.services import rodizio as svc_rodizio
from app.services.eventos import registrar
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin", tags=["admin: gestão"])
admin = exigir_perfil(*AREAS["admin"])

Origem = Literal["credito", "debito", "voucher", "cartao_online", "ifood", "app_delivery"]


async def _loja(db: AsyncSession, ator: Principal, travar: bool = False) -> Loja:
    q = select(Loja).where(Loja.id == ator.loja_id)
    loja = await db.scalar(q.with_for_update() if travar else q)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


def _texto(v: str | None) -> str | None:
    v = " ".join((v or "").split())
    return v or None


def _csv(corpo: str, nome: str) -> Response:
    return Response(
        corpo,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nome}"'},
    )


# --- Custo e margem ----------------------------------------------------------------------

COLUNAS_MARGEM = [
    "categoria",
    "produto",
    "preco",
    "custo",
    "margem",
    "margem_pct",
    "cmv_pct",
    "vendidos",
    "receita",
    "cmv",
    "lucro_bruto",
]


@router.get("/margem")
async def ver_margem(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    return await margem.relatorio(db, loja.id, relatorios.periodo(de, ate, loja.fuso))


@router.get("/margem.csv")
async def margem_csv(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    loja = await _loja(db, ator)
    p = relatorios.periodo(de, ate, loja.fuso)
    dados = await margem.relatorio(db, loja.id, p)
    corpo = relatorios.para_csv(dados["itens"], COLUNAS_MARGEM)
    return _csv(corpo, f"rgcomanda-margem-{p.de.isoformat()}-a-{p.ate.isoformat()}.csv")


# --- Resultado do período ------------------------------------------------------------------


@router.get("/resultado")
async def ver_resultado(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Receita menos taxas, CMV, equipe, entregas e contas do período."""
    loja = await _loja(db, ator)
    return await resultado.relatorio(db, loja, relatorios.periodo(de, ate, loja.fuso))


# --- Previsão de vendas -----------------------------------------------------------------


async def _previsao(
    db: AsyncSession, ator: Principal, dia: date | None, semanas: int, margem_pct: int
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    dia = dia or datetime.now(ZoneInfo(loja.fuso)).date() + timedelta(days=1)
    return await previsao.prever(db, loja, dia, semanas=semanas, margem_pct=margem_pct)


@router.get("/previsao")
async def ver_previsao(
    data: date | None = Query(default=None),
    semanas: int = Query(default=8, ge=2, le=26),
    margem_pct: int = Query(default=10, ge=0, le=100),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Padrão: amanhã, pelas últimas 8 semanas, com 10% de folga."""
    return await _previsao(db, ator, data, semanas, margem_pct)


@router.get("/previsao.csv")
async def previsao_csv(
    data: date | None = Query(default=None),
    semanas: int = Query(default=8, ge=2, le=26),
    margem_pct: int = Query(default=10, ge=0, le=100),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    dados = await _previsao(db, ator, data, semanas, margem_pct)
    corpo = relatorios.para_csv(
        dados["itens"],
        ["categoria", "produto", "unidade", "media", "minimo", "maximo", "ultimo", "sugerido"],
    )
    return _csv(corpo, f"rgcomanda-previsao-{dados['data']}.csv")


# --- Conferência de cartões e repasses ------------------------------------------------


class TaxaRecebimento(BaseModel):
    taxa_pct: Dinheiro = Field(ge=Decimal("0"), le=Decimal("50"))
    prazo_dias: int = Field(ge=0, le=conferencia.MAX_PRAZO)


class TaxasEntrada(BaseModel):
    credito: TaxaRecebimento
    debito: TaxaRecebimento
    voucher: TaxaRecebimento
    cartao_online: TaxaRecebimento
    ifood: TaxaRecebimento
    app_delivery: TaxaRecebimento


def _taxas_saida(loja: Loja) -> dict[str, Any]:
    return {
        o: {
            "taxa_pct": str(Decimal(str(c["taxa_pct"])).quantize(Decimal("0.01"))),
            "prazo_dias": int(c["prazo_dias"]),
            "nome": conferencia.NOMES[o],
        }
        for o, c in conferencia.taxas(loja).items()
    }


@router.get("/conferencia/taxas")
async def ver_taxas(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _taxas_saida(await _loja(db, ator))


@router.put("/conferencia/taxas")
async def salvar_taxas(
    entrada: TaxasEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator, travar=True)
    loja.config = {**(loja.config or {}), "conferencia": entrada.model_dump(mode="json")}
    await db.commit()
    await db.refresh(loja)
    return _taxas_saida(loja)


@router.get("/conferencia")
async def ver_conferencia(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    return await conferencia.relatorio(db, loja, relatorios.periodo(de, ate, loja.fuso))


@router.get("/conferencia.csv")
async def conferencia_csv(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    loja = await _loja(db, ator)
    p = relatorios.periodo(de, ate, loja.fuso)
    dados = await conferencia.relatorio(db, loja, p)
    corpo = relatorios.para_csv(
        dados["linhas"],
        [
            "data",
            "origem_nome",
            "vendas",
            "bruto",
            "taxa",
            "liquido_previsto",
            "recebido",
            "diferenca",
        ],
    )
    return _csv(corpo, f"rgcomanda-conferencia-{p.de.isoformat()}-a-{p.ate.isoformat()}.csv")


class RepasseEntrada(BaseModel):
    data: date
    origem: Origem
    valor: Dinheiro = Field(ge=Decimal("-9999999"), le=Decimal("9999999"))
    descricao: str | None = Field(default=None, max_length=120)

    @field_validator("descricao")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        return _texto(v)


class RepassesCsv(BaseModel):
    csv: str = Field(min_length=5, max_length=500_000)
    # Forma usada nas linhas sem a coluna de forma (ex.: extrato da maquininha).
    origem: Origem | None = None


@router.post("/conferencia/repasses", status_code=201)
async def lancar_repasse(
    entrada: RepasseEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    if entrada.valor == 0:
        raise ErroApi("valor_invalido", "Informe um valor diferente de zero.", 422)
    [r] = await conferencia.lancar(
        db,
        ator.loja_id,
        [(entrada.data, entrada.origem, entrada.valor, entrada.descricao)],
        ator.usuario_id,
    )
    await db.commit()
    return conferencia.saida_repasse(r)


@router.post("/conferencia/repasses/csv", status_code=201)
async def importar_repasses(
    entrada: RepassesCsv, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    itens = conferencia.ler_csv(entrada.csv, entrada.origem)
    novos = await conferencia.lancar(db, ator.loja_id, itens, ator.usuario_id)
    registrar(
        db,
        ator.loja_id,
        "conferencia.repasses_importados",
        usuario_id=ator.usuario_id,
        dados={"linhas": len(novos)},
    )
    await db.commit()
    return {"importados": len(novos)}


@router.delete("/conferencia/repasses/{repasse_id}", status_code=204)
async def apagar_repasse(
    repasse_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    r = await db.scalar(
        select(RepasseRecebido).where(
            RepasseRecebido.loja_id == ator.loja_id, RepasseRecebido.id == repasse_id
        )
    )
    if r is None:
        raise ErroApi("nao_encontrado", "Repasse não encontrado.", 404)
    await db.delete(r)
    await db.commit()
    return Response(status_code=204)


# --- Rodízios -------------------------------------------------------------------------


class RodizioEntrada(BaseModel):
    nome: str = Field(min_length=2, max_length=60)
    preco_adulto: Dinheiro = Field(gt=Decimal("0"), le=Decimal("9999"))
    preco_crianca: Dinheiro | None = Field(default=None, ge=Decimal("0"), le=Decimal("9999"))
    categorias: list[uuid.UUID] = Field(min_length=1, max_length=100)
    ativo: bool = True

    @field_validator("nome")
    @classmethod
    def _nome(cls, v: str) -> str:
        return " ".join(v.split())


async def _salvar_rodizio(db: AsyncSession) -> None:
    try:
        await db.flush()
    except IntegrityError as erro:
        raise ErroApi("nome_em_uso", "Já existe um rodízio com esse nome.", 409) from erro


@router.get("/rodizios")
async def listar_rodizios(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    linhas = await db.scalars(
        select(Rodizio)
        .where(Rodizio.loja_id == ator.loja_id)
        .order_by(Rodizio.ativo.desc(), func.lower(Rodizio.nome))
    )
    return [svc_rodizio.saida(r) for r in linhas]


@router.post("/rodizios", status_code=201)
async def criar_rodizio(
    entrada: RodizioEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    cats = await svc_rodizio.validar_categorias(db, ator.loja_id, entrada.categorias)
    r = Rodizio(loja_id=ator.loja_id, **{**entrada.model_dump(), "categorias": cats})
    db.add(r)
    await _salvar_rodizio(db)
    await db.commit()
    return svc_rodizio.saida(r)


@router.put("/rodizios/{rodizio_id}")
async def atualizar_rodizio(
    rodizio_id: uuid.UUID,
    entrada: RodizioEntrada,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """O novo preço vale para as mesas que entrarem no rodízio daqui em diante."""
    r = await svc_rodizio.obter(db, ator.loja_id, rodizio_id)
    cats = await svc_rodizio.validar_categorias(db, ator.loja_id, entrada.categorias)
    for campo, valor in {**entrada.model_dump(), "categorias": cats}.items():
        setattr(r, campo, valor)
    await _salvar_rodizio(db)
    await db.commit()
    return svc_rodizio.saida(r)


# --- Ponto da equipe ----------------------------------------------------------------


@router.get("/ponto")
async def relatorio_ponto(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    usuario_id: uuid.UUID | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    return await ponto.relatorio(db, loja, relatorios.periodo(de, ate, loja.fuso), usuario_id)


@router.get("/ponto.csv")
async def ponto_csv(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    usuario_id: uuid.UUID | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    loja = await _loja(db, ator)
    p = relatorios.periodo(de, ate, loja.fuso)
    dados = await ponto.relatorio(db, loja, p, usuario_id)
    linhas = [
        {
            "funcionario": f["usuario"],
            "data": d["data"],
            "marcacoes": " ".join(d["marcacoes"]),
            "horas": d["horas"],
            "pendencias": d["pendencias"],
        }
        for f in dados["funcionarios"]
        for d in f["dias"]
    ]
    corpo = relatorios.para_csv(linhas, ["funcionario", "data", "marcacoes", "horas", "pendencias"])
    return _csv(corpo, f"rgcomanda-ponto-{p.de.isoformat()}-a-{p.ate.isoformat()}.csv")


class AjustePonto(BaseModel):
    usuario_id: uuid.UUID
    tipo: Literal["entrada", "saida"]
    registrado_em: datetime
    motivo: str = Field(min_length=3, max_length=200)

    @field_validator("motivo")
    @classmethod
    def _motivo(cls, v: str) -> str:
        return " ".join(v.split())

    @field_validator("registrado_em")
    @classmethod
    def _com_fuso(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("Informe a data e hora com o fuso.")
        return v


class CancelarPonto(BaseModel):
    motivo: str = Field(min_length=3, max_length=200)


@router.post("/ponto/ajustes", status_code=201)
async def ajustar_ponto(
    entrada: AjustePonto, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    r = await ponto.ajustar(
        db,
        loja,
        usuario_id=entrada.usuario_id,
        tipo=entrada.tipo,
        registrado_em=entrada.registrado_em,
        motivo=entrada.motivo,
        ator_id=ator.usuario_id,
    )
    await db.commit()
    return ponto.saida(r, loja.fuso)


@router.post("/ponto/{registro_id}/cancelar")
async def cancelar_ponto(
    registro_id: uuid.UUID,
    entrada: CancelarPonto,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    loja = await _loja(db, ator)
    r = await ponto.cancelar(
        db, loja, registro_id, " ".join(entrada.motivo.split()), ator.usuario_id
    )
    await db.commit()
    return ponto.saida(r, loja.fuso)
