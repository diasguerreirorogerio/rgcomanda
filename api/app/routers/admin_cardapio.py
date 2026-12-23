"""Admin do cardápio: categorias, produtos, fotos, adicionais e sugestões.

Todas as rotas usam `db_loja` (sessão com RLS da loja do token) e filtram
por `loja_id` explicitamente. Cada escrita invalida o cache do cardápio público.
"""

import asyncio
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Response, UploadFile
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import (
    Categoria,
    GrupoAdicional,
    Loja,
    OpcaoAdicional,
    Produto,
    ProdutoGrupoAdicional,
    Sugestao,
)
from app.perfis import AREAS
from app.schemas.cardapio import (
    CategoriaAtualizar,
    CategoriaCriar,
    CategoriaSaida,
    GrupoAtualizar,
    GrupoCriar,
    GrupoSaida,
    Ids,
    OpcaoAtualizar,
    OpcaoCriar,
    OpcaoSaida,
    OrdemProdutos,
    ProdutoAtualizar,
    ProdutoCriar,
    ProdutoDetalhe,
    ProdutoSaida,
)
from app.services.armazenamento import get_armazenamento
from app.services.cardapio import invalidar_cache
from app.services.eventos import registrar
from app.services.imagens import TAMANHO_MAXIMO, processar_imagem
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin", tags=["admin: cardápio"])
admin = exigir_perfil(*AREAS["admin"])

MAX_SUGESTOES = 10


def _nao_encontrado(o_que: str) -> ErroApi:
    return ErroApi("nao_encontrado", f"{o_que} não encontrado(a).", 404)


async def _obter(db: AsyncSession, modelo: Any, id_: uuid.UUID, loja_id: uuid.UUID, nome: str):  # type: ignore[no-untyped-def]
    obj = await db.scalar(select(modelo).where(modelo.id == id_, modelo.loja_id == loja_id))
    if obj is None:
        raise _nao_encontrado(nome)
    return obj


async def _proxima_ordem(db: AsyncSession, coluna: Any, *filtros: Any) -> int:
    atual = await db.scalar(select(func.max(coluna)).where(*filtros))
    return (atual + 1) if atual is not None else 0


async def _reordenar(
    db: AsyncSession, itens: Sequence[Any], ids: list[uuid.UUID], o_que: str
) -> None:
    """Aplica a nova ordem. A lista deve conter exatamente os itens do escopo."""
    por_id = {i.id: i for i in itens}
    if set(por_id) != set(ids):
        raise ErroApi(
            "ordem_incompleta",
            f"Envie todos os(as) {o_que} do grupo, cada um uma vez.",
            400,
            {"esperados": len(por_id), "recebidos": len(ids)},
        )
    for posicao, id_ in enumerate(ids):
        por_id[id_].ordem = posicao


async def _commit(db: AsyncSession, loja_id: uuid.UUID) -> None:
    await db.commit()
    await invalidar_cache(loja_id)


# --- Categorias ----------------------------------------------------------------


@router.get("/categorias", response_model=list[CategoriaSaida])
async def listar_categorias(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[CategoriaSaida]:
    contagem = dict(
        (
            await db.execute(
                select(Produto.categoria_id, func.count())
                .where(Produto.loja_id == ator.loja_id)
                .group_by(Produto.categoria_id)
            )
        ).all()
    )
    categorias = await db.scalars(
        select(Categoria)
        .where(Categoria.loja_id == ator.loja_id)
        .order_by(Categoria.ordem, Categoria.nome)
    )
    return [
        CategoriaSaida.model_validate(c).model_copy(
            update={"total_produtos": contagem.get(c.id, 0)}
        )
        for c in categorias
    ]


@router.post("/categorias", response_model=CategoriaSaida, status_code=201)
async def criar_categoria(
    dados: CategoriaCriar, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Categoria:
    categoria = Categoria(
        loja_id=ator.loja_id,
        nome=dados.nome.strip(),
        ativo=dados.ativo,
        horario_disponivel=dados.horario_disponivel.model_dump()
        if dados.horario_disponivel
        else None,
        ordem=await _proxima_ordem(db, Categoria.ordem, Categoria.loja_id == ator.loja_id),
    )
    db.add(categoria)
    await _commit(db, ator.loja_id)
    return categoria


@router.patch("/categorias/{categoria_id}", response_model=CategoriaSaida)
async def atualizar_categoria(
    categoria_id: uuid.UUID,
    dados: CategoriaAtualizar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Categoria:
    categoria = await _obter(db, Categoria, categoria_id, ator.loja_id, "Categoria")
    campos = dados.model_dump(exclude_unset=True)
    if "nome" in campos and campos["nome"] is not None:
        categoria.nome = campos["nome"].strip()
    if campos.get("ativo") is not None:
        categoria.ativo = campos["ativo"]
    if "horario_disponivel" in campos:
        # null remove a restrição de horário.
        categoria.horario_disponivel = campos["horario_disponivel"]
    await _commit(db, ator.loja_id)
    return categoria


@router.delete("/categorias/{categoria_id}", status_code=204)
async def excluir_categoria(
    categoria_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    categoria = await _obter(db, Categoria, categoria_id, ator.loja_id, "Categoria")
    tem_produtos = await db.scalar(
        select(func.count()).where(
            Produto.loja_id == ator.loja_id, Produto.categoria_id == categoria.id
        )
    )
    if tem_produtos:
        raise ErroApi(
            "categoria_com_produtos",
            "Mova ou exclua os produtos desta categoria antes de excluí-la.",
            409,
            {"produtos": tem_produtos},
        )
    await db.delete(categoria)
    await _commit(db, ator.loja_id)
    return Response(status_code=204)


@router.put("/categorias/ordem", status_code=204)
async def ordenar_categorias(
    dados: Ids, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    itens = list(await db.scalars(select(Categoria).where(Categoria.loja_id == ator.loja_id)))
    await _reordenar(db, itens, dados.ids, "categorias")
    await _commit(db, ator.loja_id)
    return Response(status_code=204)


# --- Produtos ------------------------------------------------------------------


async def _detalhe(db: AsyncSession, produto: Produto) -> ProdutoDetalhe:
    grupo_ids = list(
        await db.scalars(
            select(ProdutoGrupoAdicional.grupo_id)
            .where(
                ProdutoGrupoAdicional.loja_id == produto.loja_id,
                ProdutoGrupoAdicional.produto_id == produto.id,
            )
            .order_by(ProdutoGrupoAdicional.ordem)
        )
    )
    sugestao_ids = list(
        await db.scalars(
            select(Sugestao.produto_sugerido_id)
            .where(Sugestao.loja_id == produto.loja_id, Sugestao.produto_id == produto.id)
            .order_by(Sugestao.ordem)
        )
    )
    return ProdutoDetalhe.model_validate(produto).model_copy(
        update={"grupo_ids": grupo_ids, "sugestao_ids": sugestao_ids}
    )


async def _commit_produto(db: AsyncSession, loja_id: uuid.UUID) -> None:
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise ErroApi(
            "codigo_em_uso", "Já existe um produto com este código interno.", 409
        ) from None
    await _commit(db, loja_id)


@router.get("/produtos", response_model=list[ProdutoSaida])
async def listar_produtos(
    categoria_id: uuid.UUID | None = None,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> list[Produto]:
    q = select(Produto).where(Produto.loja_id == ator.loja_id)
    if categoria_id is not None:
        q = q.where(Produto.categoria_id == categoria_id)
    return list(await db.scalars(q.order_by(Produto.ordem, Produto.nome)))


@router.get("/produtos/{produto_id}", response_model=ProdutoDetalhe)
async def obter_produto(
    produto_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> ProdutoDetalhe:
    produto = await _obter(db, Produto, produto_id, ator.loja_id, "Produto")
    return await _detalhe(db, produto)


async def _conferir_agenda(db: AsyncSession, produto: Produto) -> None:
    """Preço agendado: valor e data juntos, a partir de amanhã na loja."""
    if produto.preco_agendado is None and produto.preco_agendado_em is None:
        return
    with db.no_autoflush:
        fuso = await db.scalar(select(Loja.fuso).where(Loja.id == produto.loja_id))
    if produto.preco_agendado is None or produto.preco_agendado_em is None:
        raise ErroApi("agenda_incompleta", "Informe o novo preço e a data em que ele começa.", 422)
    if produto.preco_agendado_em <= datetime.now(ZoneInfo(fuso)).date():
        raise ErroApi("agenda_invalida", "A mudança de preço precisa ser de amanhã em diante.", 422)


@router.post("/produtos", response_model=ProdutoDetalhe, status_code=201)
async def criar_produto(
    dados: ProdutoCriar, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> ProdutoDetalhe:
    await _obter(db, Categoria, dados.categoria_id, ator.loja_id, "Categoria")
    produto = Produto(
        loja_id=ator.loja_id,
        **dados.model_dump(),
        ordem=await _proxima_ordem(
            db,
            Produto.ordem,
            Produto.loja_id == ator.loja_id,
            Produto.categoria_id == dados.categoria_id,
        ),
    )
    produto.nome = produto.nome.strip()
    await _conferir_agenda(db, produto)
    db.add(produto)
    await _commit_produto(db, ator.loja_id)
    return await _detalhe(db, produto)


@router.patch("/produtos/{produto_id}", response_model=ProdutoDetalhe)
async def atualizar_produto(
    produto_id: uuid.UUID,
    dados: ProdutoAtualizar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> ProdutoDetalhe:
    produto = await _obter(db, Produto, produto_id, ator.loja_id, "Produto")
    preco_antes = produto.preco
    agenda_antes = (produto.preco_agendado, produto.preco_agendado_em)
    campos = dados.model_dump(exclude_unset=True)
    nova_categoria = campos.pop("categoria_id", None)
    if nova_categoria is not None and nova_categoria != produto.categoria_id:
        await _obter(db, Categoria, nova_categoria, ator.loja_id, "Categoria")
        produto.categoria_id = nova_categoria
        produto.ordem = await _proxima_ordem(
            db,
            Produto.ordem,
            Produto.loja_id == ator.loja_id,
            Produto.categoria_id == nova_categoria,
        )
    for campo, valor in campos.items():
        # descricao/codigo aceitam null (limpar); os demais ignoram null.
        if valor is None and campo not in (
            "descricao",
            "codigo",
            "fiscal",
            "validade_horas",
            "limite_dia",
            "serve_pessoas",
            "preco_agendado",
            "preco_agendado_em",
        ):
            continue
        setattr(produto, campo, valor.strip() if campo == "nome" else valor)
    if (produto.preco_agendado, produto.preco_agendado_em) != agenda_antes:
        await _conferir_agenda(db, produto)
    if "disponivel" in campos:
        produto.esgotado_auto = False  # escolha da loja vale sobre o automático
        produto.volta_em = None
    if produto.preco != preco_antes:
        registrar(
            db,
            ator.loja_id,
            "produto.preco",
            ref_tabela="produto",
            ref_id=produto.id,
            usuario_id=ator.usuario_id,
            dados={"nome": produto.nome, "de": str(preco_antes), "para": str(produto.preco)},
        )
    await _commit_produto(db, ator.loja_id)
    return await _detalhe(db, produto)


@router.delete("/produtos/{produto_id}", status_code=204)
async def excluir_produto(
    produto_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    produto = await _obter(db, Produto, produto_id, ator.loja_id, "Produto")
    fotos = [produto.foto_url, produto.foto_thumb_url]
    registrar(
        db,
        ator.loja_id,
        "produto.excluido",
        ref_tabela="produto",
        ref_id=produto.id,
        usuario_id=ator.usuario_id,
        dados={"nome": produto.nome, "valor": str(produto.preco)},
    )
    await db.delete(produto)
    await _commit(db, ator.loja_id)
    await _remover_arquivos(fotos)
    return Response(status_code=204)


@router.put("/produtos/ordem", status_code=204)
async def ordenar_produtos(
    dados: OrdemProdutos, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    itens = list(
        await db.scalars(
            select(Produto).where(
                Produto.loja_id == ator.loja_id, Produto.categoria_id == dados.categoria_id
            )
        )
    )
    await _reordenar(db, itens, dados.ids, "produtos da categoria")
    await _commit(db, ator.loja_id)
    return Response(status_code=204)


@router.put("/produtos/{produto_id}/adicionais", response_model=ProdutoDetalhe)
async def definir_adicionais_do_produto(
    produto_id: uuid.UUID,
    dados: Ids,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> ProdutoDetalhe:
    """Define os grupos de adicionais do produto, na ordem enviada."""
    produto = await _obter(db, Produto, produto_id, ator.loja_id, "Produto")
    existentes = set(
        await db.scalars(
            select(GrupoAdicional.id).where(
                GrupoAdicional.loja_id == ator.loja_id, GrupoAdicional.id.in_(dados.ids)
            )
        )
    )
    faltando = [str(i) for i in dados.ids if i not in existentes]
    if faltando:
        raise ErroApi(
            "grupo_inexistente", "Grupo de adicionais não encontrado.", 404, {"ids": faltando}
        )
    await db.execute(
        delete(ProdutoGrupoAdicional).where(
            ProdutoGrupoAdicional.loja_id == ator.loja_id,
            ProdutoGrupoAdicional.produto_id == produto.id,
        )
    )
    db.add_all(
        ProdutoGrupoAdicional(loja_id=ator.loja_id, produto_id=produto.id, grupo_id=g, ordem=i)
        for i, g in enumerate(dados.ids)
    )
    await _commit(db, ator.loja_id)
    return await _detalhe(db, produto)


@router.put("/produtos/{produto_id}/sugestoes", response_model=ProdutoDetalhe)
async def definir_sugestoes_do_produto(
    produto_id: uuid.UUID,
    dados: Ids,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> ProdutoDetalhe:
    """Define os produtos do "leve também", na ordem enviada."""
    produto = await _obter(db, Produto, produto_id, ator.loja_id, "Produto")
    if produto.id in dados.ids:
        raise ErroApi("sugestao_invalida", "Um produto não pode sugerir a si mesmo.", 400)
    if len(dados.ids) > MAX_SUGESTOES:
        raise ErroApi("sugestoes_demais", f"Escolha no máximo {MAX_SUGESTOES} sugestões.", 400)
    existentes = set(
        await db.scalars(
            select(Produto.id).where(Produto.loja_id == ator.loja_id, Produto.id.in_(dados.ids))
        )
    )
    faltando = [str(i) for i in dados.ids if i not in existentes]
    if faltando:
        raise ErroApi("produto_inexistente", "Produto não encontrado.", 404, {"ids": faltando})
    await db.execute(
        delete(Sugestao).where(Sugestao.loja_id == ator.loja_id, Sugestao.produto_id == produto.id)
    )
    db.add_all(
        Sugestao(loja_id=ator.loja_id, produto_id=produto.id, produto_sugerido_id=s, ordem=i)
        for i, s in enumerate(dados.ids)
    )
    await _commit(db, ator.loja_id)
    return await _detalhe(db, produto)


# --- Foto do produto -------------------------------------------------------------


async def _remover_arquivos(urls: list[str | None]) -> None:
    armazenamento = get_armazenamento()
    for url in urls:
        if url:
            await armazenamento.remover(url)


@router.post("/produtos/{produto_id}/foto", response_model=ProdutoDetalhe)
async def enviar_foto(
    produto_id: uuid.UUID,
    arquivo: UploadFile = File(description="JPEG, PNG ou WebP até 5 MB"),
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> ProdutoDetalhe:
    produto = await _obter(db, Produto, produto_id, ator.loja_id, "Produto")
    dados = await arquivo.read(TAMANHO_MAXIMO + 1)
    imagem = await asyncio.to_thread(processar_imagem, dados)

    armazenamento = get_armazenamento()
    base = f"{ator.loja_id}/produtos/{produto.id}-{uuid.uuid4().hex[:12]}"
    url = await armazenamento.salvar(f"{base}-800.webp", imagem.grande, "image/webp")
    url_thumb = await armazenamento.salvar(f"{base}-200.webp", imagem.miniatura, "image/webp")

    antigas = [produto.foto_url, produto.foto_thumb_url]
    produto.foto_url, produto.foto_thumb_url = url, url_thumb
    try:
        await _commit(db, ator.loja_id)
    except Exception:
        await _remover_arquivos([url, url_thumb])
        raise
    await _remover_arquivos(antigas)
    return await _detalhe(db, produto)


@router.delete("/produtos/{produto_id}/foto", response_model=ProdutoDetalhe)
async def remover_foto(
    produto_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> ProdutoDetalhe:
    produto = await _obter(db, Produto, produto_id, ator.loja_id, "Produto")
    antigas = [produto.foto_url, produto.foto_thumb_url]
    produto.foto_url = produto.foto_thumb_url = None
    await _commit(db, ator.loja_id)
    await _remover_arquivos(antigas)
    return await _detalhe(db, produto)


# --- Grupos e opções de adicionais ---------------------------------------------


async def _grupo_saida(db: AsyncSession, grupo: GrupoAdicional) -> GrupoSaida:
    opcoes = await db.scalars(
        select(OpcaoAdicional)
        .where(OpcaoAdicional.loja_id == grupo.loja_id, OpcaoAdicional.grupo_id == grupo.id)
        .order_by(OpcaoAdicional.ordem, OpcaoAdicional.nome)
    )
    total = await db.scalar(
        select(func.count()).where(
            ProdutoGrupoAdicional.loja_id == grupo.loja_id,
            ProdutoGrupoAdicional.grupo_id == grupo.id,
        )
    )
    return GrupoSaida.model_validate(grupo).model_copy(
        update={
            "opcoes": [OpcaoSaida.model_validate(o) for o in opcoes],
            "total_produtos": total or 0,
        }
    )


@router.get("/adicionais", response_model=list[GrupoSaida])
async def listar_grupos(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> list[GrupoSaida]:
    grupos = await db.scalars(
        select(GrupoAdicional)
        .where(GrupoAdicional.loja_id == ator.loja_id)
        .order_by(GrupoAdicional.nome)
    )
    return [await _grupo_saida(db, g) for g in grupos]


@router.post("/adicionais", response_model=GrupoSaida, status_code=201)
async def criar_grupo(
    dados: GrupoCriar, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> GrupoSaida:
    grupo = GrupoAdicional(
        loja_id=ator.loja_id,
        nome=dados.nome.strip(),
        min_escolhas=dados.min_escolhas,
        max_escolhas=dados.max_escolhas,
        obrigatorio=dados.obrigatorio,
    )
    db.add(grupo)
    await db.flush()
    db.add_all(
        OpcaoAdicional(
            loja_id=ator.loja_id,
            grupo_id=grupo.id,
            nome=o.nome.strip(),
            preco_extra=o.preco_extra,
            disponivel=o.disponivel,
            ordem=i,
        )
        for i, o in enumerate(dados.opcoes)
    )
    await _commit(db, ator.loja_id)
    return await _grupo_saida(db, grupo)


@router.patch("/adicionais/{grupo_id}", response_model=GrupoSaida)
async def atualizar_grupo(
    grupo_id: uuid.UUID,
    dados: GrupoAtualizar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> GrupoSaida:
    grupo = await _obter(db, GrupoAdicional, grupo_id, ator.loja_id, "Grupo de adicionais")
    if dados.nome is not None:
        grupo.nome = dados.nome.strip()
    minimo = dados.min_escolhas if dados.min_escolhas is not None else grupo.min_escolhas
    maximo = dados.max_escolhas if dados.max_escolhas is not None else grupo.max_escolhas
    if dados.obrigatorio is True and minimo == 0:
        minimo = 1
    elif dados.obrigatorio is False:
        minimo = 0
    if maximo < minimo:
        raise ErroApi(
            "escolhas_invalidas",
            "O máximo de escolhas não pode ser menor que o mínimo.",
            422,
            {"min_escolhas": minimo, "max_escolhas": maximo},
        )
    grupo.min_escolhas, grupo.max_escolhas, grupo.obrigatorio = minimo, maximo, minimo >= 1
    await _commit(db, ator.loja_id)
    return await _grupo_saida(db, grupo)


@router.delete("/adicionais/{grupo_id}", status_code=204)
async def excluir_grupo(
    grupo_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    """Exclui o grupo, suas opções e o vínculo com os produtos."""
    grupo = await _obter(db, GrupoAdicional, grupo_id, ator.loja_id, "Grupo de adicionais")
    await db.delete(grupo)
    await _commit(db, ator.loja_id)
    return Response(status_code=204)


@router.post("/adicionais/{grupo_id}/opcoes", response_model=OpcaoSaida, status_code=201)
async def criar_opcao(
    grupo_id: uuid.UUID,
    dados: OpcaoCriar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> OpcaoAdicional:
    grupo = await _obter(db, GrupoAdicional, grupo_id, ator.loja_id, "Grupo de adicionais")
    opcao = OpcaoAdicional(
        loja_id=ator.loja_id,
        grupo_id=grupo.id,
        nome=dados.nome.strip(),
        preco_extra=dados.preco_extra,
        disponivel=dados.disponivel,
        ordem=await _proxima_ordem(
            db,
            OpcaoAdicional.ordem,
            OpcaoAdicional.loja_id == ator.loja_id,
            OpcaoAdicional.grupo_id == grupo.id,
        ),
    )
    db.add(opcao)
    await _commit(db, ator.loja_id)
    return opcao


@router.patch("/adicionais/opcoes/{opcao_id}", response_model=OpcaoSaida)
async def atualizar_opcao(
    opcao_id: uuid.UUID,
    dados: OpcaoAtualizar,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> OpcaoAdicional:
    opcao = await _obter(db, OpcaoAdicional, opcao_id, ator.loja_id, "Opção")
    if dados.nome is not None:
        opcao.nome = dados.nome.strip()
    if dados.preco_extra is not None:
        opcao.preco_extra = dados.preco_extra
    if dados.disponivel is not None:
        opcao.disponivel = dados.disponivel
        opcao.esgotado_auto = False
    await _commit(db, ator.loja_id)
    return opcao


@router.delete("/adicionais/opcoes/{opcao_id}", status_code=204)
async def excluir_opcao(
    opcao_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> Response:
    opcao = await _obter(db, OpcaoAdicional, opcao_id, ator.loja_id, "Opção")
    await db.delete(opcao)
    await _commit(db, ator.loja_id)
    return Response(status_code=204)


@router.put("/adicionais/{grupo_id}/opcoes/ordem", status_code=204)
async def ordenar_opcoes(
    grupo_id: uuid.UUID,
    dados: Ids,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> Response:
    grupo = await _obter(db, GrupoAdicional, grupo_id, ator.loja_id, "Grupo de adicionais")
    itens = list(
        await db.scalars(
            select(OpcaoAdicional).where(
                OpcaoAdicional.loja_id == ator.loja_id, OpcaoAdicional.grupo_id == grupo.id
            )
        )
    )
    await _reordenar(db, itens, dados.ids, "opções do grupo")
    await _commit(db, ator.loja_id)
    return Response(status_code=204)
