"""Montagem do cardápio público e seu cache no Redis.

O cache guarda só a estrutura (categorias, produtos, adicionais). O que
depende do relógio (categoria dentro do horário) é calculado a cada
requisição, para o cache não precisar expirar na virada de horário.
Toda escrita no cardápio chama `invalidar_cache`.
"""

import json
import logging
import uuid
from collections import defaultdict
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Categoria,
    GrupoAdicional,
    Loja,
    OpcaoAdicional,
    Pedido,
    PedidoItem,
    Produto,
    ProdutoGrupoAdicional,
    Sugestao,
)
from app.redis import get_redis
from app.services import combos
from app.services.promocoes import aplicar_no_cardapio, promocoes_ativas

log = logging.getLogger(__name__)

CACHE_TTL_S = 600

# "Mais pedidos": quantos aparecem, em quantos dias e o mínimo de pedidos.
MAIS_PEDIDOS_QTD = 6
MAIS_PEDIDOS_DIAS = 30
MAIS_PEDIDOS_MINIMO = 3


def _chave(loja_id: uuid.UUID | str) -> str:
    return f"rgcomanda:cardapio:v2:{loja_id}"


async def invalidar_cache(loja_id: uuid.UUID | str) -> None:
    try:
        await get_redis().delete(_chave(loja_id))
    except Exception:  # noqa: BLE001 - cache fora não pode derrubar a escrita
        log.warning("cardapio_cache_invalidacao_falhou", extra={"loja_id": str(loja_id)})


def dentro_do_horario(horario: dict[str, Any] | None, agora: datetime) -> bool:
    """`agora` já no fuso da loja. Janela com fim < início atravessa a meia-noite
    (o dia considerado é o do início da janela)."""
    if not horario:
        return True
    inicio = time.fromisoformat(horario["inicio"])
    fim = time.fromisoformat(horario["fim"])
    dias = horario.get("dias")
    hora = agora.time().replace(second=0, microsecond=0)
    dia = agora.weekday()

    if inicio < fim:
        return inicio <= hora < fim and (dias is None or dia in dias)
    # Atravessa a meia-noite: 18:00-02:00.
    if hora >= inicio:
        return dias is None or dia in dias
    if hora < fim:
        return dias is None or (dia - 1) % 7 in dias
    return False


IDIOMAS = ("en", "es")
CAMPOS_TRADUZIVEIS = ("nome", "descricao")


def config_idiomas(loja: Loja) -> dict[str, Any]:
    """`ativos`: idiomas além do português que o cliente pode escolher;
    `boas_vindas`: a mensagem de boas-vindas em cada idioma."""
    cfg = (loja.config or {}).get("idiomas") or {}
    ativos = [i for i in cfg.get("ativos") or [] if i in IDIOMAS]
    boas_vindas = {k: v for k, v in (cfg.get("boas_vindas") or {}).items() if k in IDIOMAS and v}
    return {"ativos": ativos, "boas_vindas": boas_vindas}


def _tr(traducoes: dict[str, Any] | None, campo: str | None = None) -> dict[str, Any]:
    """Guarda as traduções no item do cache, só quando existem."""
    if not traducoes:
        return {}
    if campo:  # texto solto (ex.: boas-vindas): {"en": "..."}
        return {"_tr": {i: {campo: t} for i, t in traducoes.items() if t}}
    limpo = {
        i: {c: v for c, v in (t or {}).items() if c in CAMPOS_TRADUZIVEIS and v}
        for i, t in traducoes.items()
        if i in IDIOMAS
    }
    limpo = {i: t for i, t in limpo.items() if t}
    return {"_tr": limpo} if limpo else {}


def traduzir(estrutura: Any, idioma: str | None) -> Any:
    """Troca nome e descrição pelo idioma pedido, quando há tradução (o que
    falta fica em português), e tira as traduções da resposta."""
    if isinstance(estrutura, list):
        return [traduzir(i, idioma) for i in estrutura]
    if not isinstance(estrutura, dict):
        return estrutura
    saida = {k: traduzir(v, idioma) for k, v in estrutura.items() if k != "_tr"}
    if idioma and idioma in IDIOMAS:
        for campo, texto in ((estrutura.get("_tr") or {}).get(idioma) or {}).items():
            if texto:
                saida[campo] = texto
    return saida


async def _mais_pedidos(db: AsyncSession, loja: Loja) -> list[str]:
    """Produtos presentes em mais pedidos nos últimos dias, do maior para o menor.
    Traz sobra, porque os indisponíveis e os destaques saem depois."""
    if not (loja.config or {}).get("mostrar_mais_pedidos"):
        return []
    vezes = func.count(PedidoItem.pedido_id.distinct())
    ids = await db.scalars(
        select(PedidoItem.produto_id)
        .join(Pedido, and_(Pedido.loja_id == PedidoItem.loja_id, Pedido.id == PedidoItem.pedido_id))
        .where(
            PedidoItem.loja_id == loja.id,
            PedidoItem.status == "normal",
            PedidoItem.produto_id.is_not(None),
            Pedido.status != "cancelado",
            Pedido.criado_em >= datetime.now(UTC) - timedelta(days=MAIS_PEDIDOS_DIAS),
        )
        .group_by(PedidoItem.produto_id)
        .having(vezes >= MAIS_PEDIDOS_MINIMO)
        .order_by(vezes.desc(), PedidoItem.produto_id)
        .limit(MAIS_PEDIDOS_QTD * 5)
    )
    return [str(i) for i in ids]


async def _montar(db: AsyncSession, loja: Loja) -> dict[str, Any]:
    """Lê o cardápio da loja. `db` precisa estar restrita à loja (RLS)."""
    categorias = list(
        await db.scalars(
            select(Categoria)
            .where(Categoria.loja_id == loja.id, Categoria.ativo.is_(True))
            .order_by(Categoria.ordem, Categoria.nome)
        )
    )
    produtos = list(
        await db.scalars(
            select(Produto).where(Produto.loja_id == loja.id).order_by(Produto.ordem, Produto.nome)
        )
    )
    grupos = {
        g.id: g
        for g in await db.scalars(select(GrupoAdicional).where(GrupoAdicional.loja_id == loja.id))
    }
    opcoes_por_grupo: dict[uuid.UUID, list[dict]] = defaultdict(list)
    for o in await db.scalars(
        select(OpcaoAdicional)
        .where(OpcaoAdicional.loja_id == loja.id, OpcaoAdicional.disponivel.is_(True))
        .order_by(OpcaoAdicional.ordem, OpcaoAdicional.nome)
    ):
        opcoes_por_grupo[o.grupo_id].append(
            {
                "id": str(o.id),
                "nome": o.nome,
                "preco_extra": str(o.preco_extra),
                **_tr(o.traducoes),
            }
        )
    grupos_por_produto: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for v in await db.scalars(
        select(ProdutoGrupoAdicional)
        .where(ProdutoGrupoAdicional.loja_id == loja.id)
        .order_by(ProdutoGrupoAdicional.ordem)
    ):
        grupos_por_produto[v.produto_id].append(v.grupo_id)
    sugestoes: dict[uuid.UUID, list[str]] = defaultdict(list)
    for s in await db.scalars(
        select(Sugestao).where(Sugestao.loja_id == loja.id).order_by(Sugestao.ordem)
    ):
        sugestoes[s.produto_id].append(str(s.produto_sugerido_id))

    def _grupo(gid: uuid.UUID) -> dict[str, Any]:
        g = grupos[gid]
        return {
            "id": str(g.id),
            "nome": g.nome,
            "min_escolhas": g.min_escolhas,
            "max_escolhas": g.max_escolhas,
            "obrigatorio": g.obrigatorio,
            "opcoes": opcoes_por_grupo.get(gid, []),
            **_tr(g.traducoes),
        }

    partes_combo = await combos.componentes(db, loja.id)

    def _inclui(p: Produto) -> list[dict[str, Any]] | None:
        partes = partes_combo.get(p.id)
        if not partes:
            return None
        return [{"nome": c.nome, "quantidade": str(q.normalize())} for c, q in partes]

    produtos_por_categoria: dict[uuid.UUID, list[dict]] = defaultdict(list)
    ids_visiveis: set[str] = set()
    for p in produtos:
        disponivel = p.disponivel and all(c.disponivel for c, _ in partes_combo.get(p.id, []))
        produtos_por_categoria[p.categoria_id].append(
            {
                "id": str(p.id),
                "nome": p.nome,
                "descricao": p.descricao,
                "preco": str(p.preco),
                "unidade": p.unidade,
                "foto_url": p.foto_url,
                "foto_thumb_url": p.foto_thumb_url,
                "disponivel": disponivel,
                "destaque": p.destaque,
                "so_equipe": p.so_equipe,
                "alergenos": list(p.alergenos or []),
                "limite_dia": p.limite_dia,
                "serve_pessoas": p.serve_pessoas,
                "observacoes_rapidas": list(p.observacoes_rapidas or []),
                "inclui": _inclui(p),
                "grupos": [_grupo(gid) for gid in grupos_por_produto.get(p.id, [])],
                "sugestoes": sugestoes.get(p.id, []),
                **_tr(p.traducoes),
            }
        )

    saida_categorias = []
    for c in categorias:
        itens = produtos_por_categoria.get(c.id, [])
        if not itens:
            continue
        ids_visiveis.update(i["id"] for i in itens)
        saida_categorias.append(
            {
                "id": str(c.id),
                "nome": c.nome,
                "horario_disponivel": c.horario_disponivel,
                "produtos": itens,
                **_tr(c.traducoes),
            }
        )
    # Sugestões só para produtos que o cliente consegue ver.
    for cat in saida_categorias:
        for item in cat["produtos"]:
            item["sugestoes"] = [s for s in item["sugestoes"] if s in ids_visiveis]

    return {
        "loja": {
            "nome": loja.nome,
            "slug": loja.slug,
            "logo_url": loja.logo_url,
            "cor_primaria": loja.cor_primaria,
            "fuso": loja.fuso,
            "mensagem_boas_vindas": (loja.config or {}).get("mensagem_boas_vindas") or None,
            **_tr(config_idiomas(loja)["boas_vindas"], campo="mensagem_boas_vindas"),
            "idiomas": ["pt", *config_idiomas(loja)["ativos"]],
        },
        "categorias": saida_categorias,
        "promocoes": await promocoes_ativas(db, loja.id),
        "ranking": await _mais_pedidos(db, loja),
    }


async def obter_estrutura(db: AsyncSession, loja: Loja) -> dict[str, Any]:
    """Estrutura do cardápio, do cache quando possível."""
    r = get_redis()
    try:
        em_cache = await r.get(_chave(loja.id))
    except Exception:  # noqa: BLE001
        em_cache = None
        log.warning("cardapio_cache_leitura_falhou", extra={"loja_id": str(loja.id)})
    if em_cache:
        return json.loads(em_cache)

    estrutura = await _montar(db, loja)
    try:
        await r.set(_chave(loja.id), json.dumps(estrutura, ensure_ascii=False), ex=CACHE_TTL_S)
    except Exception:  # noqa: BLE001
        log.warning("cardapio_cache_escrita_falhou", extra={"loja_id": str(loja.id)})
    return estrutura


def visivel_ao_cliente(estrutura: dict[str, Any]) -> dict[str, Any]:
    """Tira o que só a equipe lança (e a categoria que ficar vazia)."""
    fora = {p["id"] for c in estrutura["categorias"] for p in c["produtos"] if p.get("so_equipe")}
    if not fora:
        return estrutura
    categorias = []
    for c in estrutura["categorias"]:
        produtos = [
            {**p, "sugestoes": [s for s in p["sugestoes"] if s not in fora]}
            for p in c["produtos"]
            if p["id"] not in fora
        ]
        if produtos:
            categorias.append({**c, "produtos": produtos})
    return {**estrutura, "categorias": categorias}


def aplicar_horario(estrutura: dict[str, Any], agora_utc: datetime) -> dict[str, Any]:
    """Acrescenta `disponivel_agora` em cada categoria e as listas de destaques e
    de mais pedidos (sem repetir os destaques)."""
    fuso = ZoneInfo(estrutura["loja"]["fuso"])
    agora = agora_utc.astimezone(fuso)
    destaques: list[str] = []
    vendaveis: set[str] = set()
    categorias = []
    for c in estrutura["categorias"]:
        aberta = dentro_do_horario(c["horario_disponivel"], agora)
        categorias.append({**c, "disponivel_agora": aberta})
        if aberta:
            destaques.extend(p["id"] for p in c["produtos"] if p["destaque"] and p["disponivel"])
            vendaveis.update(p["id"] for p in c["produtos"] if p["disponivel"])
    ranking = [i for i in estrutura.get("ranking") or [] if i in vendaveis - set(destaques)]
    base = {k: v for k, v in estrutura.items() if k != "ranking"}
    return aplicar_no_cardapio(
        {
            **base,
            "categorias": categorias,
            "destaques": destaques,
            "mais_pedidos": ranking[:MAIS_PEDIDOS_QTD],
        },
        agora_utc,
    )
