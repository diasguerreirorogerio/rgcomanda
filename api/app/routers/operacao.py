"""Operação do dia (equipe) e ferramentas do dono: histórico, resumo do dia e
mudanças em lote no cardápio."""

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, Produto
from app.perfis import AREAS
from app.schemas.cardapio import ProdutoDetalhe
from app.services import cardapio_lote as lote
from app.services import checklist, historico, operacao
from app.services.cardapio import invalidar_cache, obter_estrutura, visivel_ao_cliente
from app.services.cardapio_pdf import pdf_do_cardapio
from app.services.eventos import registrar
from app.services.relatorios import Periodo, para_csv, periodo
from app.tenancy import Principal, db_loja, exigir_perfil

router_equipe = APIRouter(prefix="/painel", tags=["operação do dia"])
router_admin = APIRouter(prefix="/admin", tags=["admin: operação"])

equipe = exigir_perfil(*AREAS["painel"])
admin = exigir_perfil(*AREAS["admin"])


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    return await db.scalar(select(Loja).where(Loja.id == ator.loja_id))


# --- Equipe: esgotado hoje e pausa ----------------------------------------------------------


class DisponibilidadeEntrada(BaseModel):
    disponivel: bool
    # Esgotado só por hoje: volta sozinho às 5h da manhã.
    so_hoje: bool = True


@router_equipe.get("/produtos")
async def listar_produtos(
    ator: Principal = Depends(equipe), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    return await operacao.listar_disponibilidade(db, ator.loja_id)


@router_equipe.put("/produtos/{produto_id}/disponibilidade")
async def mudar_disponibilidade(
    produto_id: uuid.UUID,
    entrada: DisponibilidadeEntrada,
    ator: Principal = Depends(equipe),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    p = await operacao.definir_disponibilidade(
        db,
        await _loja(db, ator),
        produto_id,
        disponivel=entrada.disponivel,
        so_hoje=entrada.so_hoje,
        usuario_id=ator.usuario_id,
    )
    return operacao.disponibilidade_saida(p)


class PausaEntrada(BaseModel):
    minutos: int = Field(ge=0, le=operacao.MAX_PAUSA_MIN)


@router_equipe.get("/pausa")
async def ver_pausa(
    ator: Principal = Depends(equipe), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    ate = operacao.pausa_ate(await _loja(db, ator))
    return {"pausada_ate": ate.isoformat() if ate else None}


@router_equipe.put("/pausa")
async def mudar_pausa(
    entrada: PausaEntrada, ator: Principal = Depends(equipe), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Segura os pedidos do cliente (QR e online). A equipe continua lançando."""
    ate = await operacao.definir_pausa(db, ator.loja_id, entrada.minutos, ator.usuario_id)
    return {"pausada_ate": ate.isoformat() if ate else None}


# --- Recado para a equipe --------------------------------------------------------------------


class RecadoEntrada(BaseModel):
    texto: str = Field(default="", max_length=280)
    dias: int = Field(default=1, ge=1, le=30)


@router_equipe.get("/recado")
async def ver_recado(
    ator: Principal = Depends(equipe), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return {"recado": operacao.recado(await _loja(db, ator))}


@router_admin.put("/recado")
async def mudar_recado(
    entrada: RecadoEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Aviso no topo das telas internas. Texto vazio tira."""
    r = await operacao.definir_recado(
        db, ator.loja_id, entrada.texto.strip(), entrada.dias, ator.usuario_id, ator.nome
    )
    return {"recado": r}


# --- Checklist de abertura e fechamento ------------------------------------------------------

Tarefa = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]


class ChecklistEntrada(BaseModel):
    abertura: list[Tarefa] = Field(default_factory=list, max_length=40)
    fechamento: list[Tarefa] = Field(default_factory=list, max_length=40)


class MarcaEntrada(BaseModel):
    feito: bool


@router_equipe.get("/checklist")
async def ver_checklist(
    ator: Principal = Depends(equipe), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Tarefas de hoje e quem marcou. O dia vira às 5h da manhã."""
    return await checklist.situacao(db, await _loja(db, ator))


@router_equipe.put("/checklist/{item_id}")
async def marcar_checklist(
    item_id: uuid.UUID,
    entrada: MarcaEntrada,
    ator: Principal = Depends(equipe),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    return await checklist.marcar(
        db, await _loja(db, ator), item_id, entrada.feito, ator.usuario_id
    )


@router_admin.put("/checklist")
async def definir_checklist(
    entrada: ChecklistEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Troca as duas listas. Lista vazia tira."""
    return await checklist.definir(db, ator.loja_id, entrada.model_dump(), ator.usuario_id)


# --- Dono: resumo do dia e histórico ----------------------------------------------------------


@router_admin.get("/hoje")
async def hoje(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return await operacao.resumo_do_dia(db, await _loja(db, ator))


Grupo = Literal["importantes", "pedidos", "contas", "caixa", "cardapio", "estoque", "todos"]


async def _periodo(db: AsyncSession, ator: Principal, de: date | None, ate: date | None) -> Periodo:
    fuso = (await _loja(db, ator)).fuso
    ate = ate or datetime.now(ZoneInfo(fuso)).date()
    return periodo(de or ate - timedelta(days=6), ate, fuso)


@router_admin.get("/historico")
async def ver_historico(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    grupo: Grupo = Query(default="importantes"),
    usuario_id: uuid.UUID | None = Query(default=None),
    pagina: int = Query(default=1, ge=1, le=10_000),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Quem fez o quê (padrão: últimos 7 dias, só o que mexe com dinheiro)."""
    p = await _periodo(db, ator, de, ate)
    por_pagina = 50
    total, itens = await historico.listar(
        db,
        ator.loja_id,
        p,
        grupo=grupo,
        usuario_id=usuario_id,
        limite=por_pagina,
        pular=(pagina - 1) * por_pagina,
    )
    return {"total": total, "por_pagina": por_pagina, "itens": itens}


@router_admin.get("/historico.csv")
async def historico_csv(
    de: date | None = Query(default=None),
    ate: date | None = Query(default=None),
    grupo: Grupo = Query(default="importantes"),
    usuario_id: uuid.UUID | None = Query(default=None),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    p = await _periodo(db, ator, de, ate)
    _, itens = await historico.listar(
        db, ator.loja_id, p, grupo=grupo, usuario_id=usuario_id, limite=historico.MAX_CSV
    )
    return _csv(
        para_csv(historico.linhas_csv(itens, p.fuso), historico.COLUNAS),
        f"rgcomanda-historico-{p.de.isoformat()}-a-{p.ate.isoformat()}.csv",
    )


def _csv(corpo: str, arquivo: str) -> Response:
    return Response(
        corpo,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{arquivo}"'},
    )


def _registrar_preco(
    db: AsyncSession, ator: Principal, produto_id: uuid.UUID, nome: str, de: Any, para: Any
) -> None:
    registrar(
        db,
        ator.loja_id,
        "produto.preco",
        ref_tabela="produto",
        ref_id=produto_id,
        usuario_id=ator.usuario_id,
        dados={"nome": nome, "de": str(de), "para": str(para)},
    )


# --- Dono: cardápio em lote ---------------------------------------------------------------------


class ReajusteEntrada(BaseModel):
    # Vazio: todas as categorias.
    categoria_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)
    tipo: Literal["pct", "valor"]
    # Percentual ("8.5") ou reais ("-1.00"); negativo baixa o preço.
    valor: Decimal = Field(max_digits=8, decimal_places=2, ge=Decimal("-9999"), le=Decimal("9999"))
    arredondamento: Literal["centavo", "5c", "10c", "50c", "real", "final90"] = "centavo"
    aplicar: bool = False


@router_admin.post("/produtos/reajuste")
async def reajustar(
    entrada: ReajusteEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Sem `aplicar`, só a prévia. Pedidos já feitos não mudam de preço."""
    if entrada.valor == 0:
        raise ErroApi("reajuste_invalido", "Informe um valor diferente de zero.", 422)
    mudancas = await lote.reajustar(
        db,
        ator.loja_id,
        categoria_ids=entrada.categoria_ids,
        tipo=entrada.tipo,
        valor=entrada.valor,
        arredondamento=entrada.arredondamento,
        aplicar=entrada.aplicar,
    )
    if entrada.aplicar and mudancas:
        for m in mudancas:
            _registrar_preco(db, ator, uuid.UUID(m["produto_id"]), m["nome"], m["de"], m["para"])
        await db.commit()
        await invalidar_cache(ator.loja_id)
    return {"aplicado": entrada.aplicar, "mudancas": mudancas}


@router_admin.post("/produtos/{produto_id}/duplicar", status_code=201)
async def duplicar_produto(
    produto_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> ProdutoDetalhe:
    from app.routers.admin_cardapio import _detalhe

    original = await db.scalar(
        select(Produto).where(Produto.loja_id == ator.loja_id, Produto.id == produto_id)
    )
    if original is None:
        raise ErroApi("nao_encontrado", "Produto não encontrado.", 404)
    copia = await lote.duplicar(db, original)
    await db.commit()
    await invalidar_cache(ator.loja_id)
    return await _detalhe(db, copia)


@router_admin.get("/cardapio.csv")
async def exportar_cardapio(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    return _csv(await lote.exportar(db, ator.loja_id), "rgcomanda-cardapio.csv")


@router_admin.get("/cardapio.pdf")
async def cardapio_para_imprimir(
    descricao: bool = Query(default=True),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    """Cardápio em A4, com os produtos disponíveis agora no cadastro."""
    loja = await _loja(db, ator)
    pdf = pdf_do_cardapio(
        loja, visivel_ao_cliente(await obter_estrutura(db, loja)), com_descricao=descricao
    )
    if pdf is None:
        raise ErroApi("cardapio_vazio", "Nenhum produto disponível para imprimir.", 404)
    return Response(
        pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="cardapio.pdf"'},
    )


@router_admin.post("/cardapio/importar")
async def importar_cardapio(
    arquivo: UploadFile = File(description="CSV com categoria, nome e preco"),
    aplicar: bool = Query(default=False),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Sem `aplicar`, só a prévia. Com algum erro, nada é gravado."""
    conteudo = await arquivo.read(lote.MAX_BYTES + 1)
    try:
        r = await lote.importar(db, ator.loja_id, conteudo, aplicar=aplicar)
    except IntegrityError:
        await db.rollback()
        raise ErroApi("codigo_em_uso", "Um código interno ficou repetido.", 409) from None
    aplicado = aplicar and not r.erros
    if aplicado:
        for produto, de, para in r.precos:
            _registrar_preco(db, ator, produto.id, produto.nome, de, para)
        registrar(
            db,
            ator.loja_id,
            "cardapio.importado",
            usuario_id=ator.usuario_id,
            dados={"produtos": r.criar + r.atualizar, "criados": r.criar},
        )
        await db.commit()
        await invalidar_cache(ator.loja_id)
    else:
        await db.rollback()
    return {
        "aplicado": aplicado,
        "criar": r.criar,
        "atualizar": r.atualizar,
        "iguais": r.iguais,
        "categorias_novas": r.categorias_novas,
        "erros": r.erros[:100],
        "total_erros": len(r.erros),
        "mudancas": r.mudancas[:200],
    }
