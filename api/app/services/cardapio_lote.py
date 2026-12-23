"""Mudanças em lote no cardápio: reajuste de preços, cópia de produto e
planilha (CSV) para exportar e importar."""

import csv
import io
import unicodedata
import uuid
from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import (
    Categoria,
    ComboItem,
    FichaTecnica,
    Produto,
    ProdutoGrupoAdicional,
    Sugestao,
)
from app.schemas.cardapio import ProdutoCriar
from app.schemas.comum import arredondar
from app.services.armazenamento import get_armazenamento
from app.services.relatorios import para_csv

# --- Reajuste ----------------------------------------------------------------------------

PASSOS = {
    "centavo": Decimal("0.01"),
    "5c": Decimal("0.05"),
    "10c": Decimal("0.10"),
    "50c": Decimal("0.50"),
    "real": Decimal("1.00"),
}


def arredondar_preco(valor: Decimal, modo: str) -> Decimal:
    """`final90`: o preço terminado em ,90 mais próximo; os demais, o múltiplo
    mais próximo do passo."""
    if modo == "final90":
        base = (valor - Decimal("0.90")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return max(base, Decimal("0")) + Decimal("0.90")
    passo = PASSOS[modo]
    return arredondar((valor / passo).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * passo)


async def reajustar(
    db: AsyncSession,
    loja_id: uuid.UUID,
    *,
    categoria_ids: list[uuid.UUID],
    tipo: str,
    valor: Decimal,
    arredondamento: str,
    aplicar: bool,
) -> list[dict[str, Any]]:
    """Devolve só os preços que mudam. Produto com preço zero fica de fora."""
    q = select(Produto).where(Produto.loja_id == loja_id, Produto.preco > 0)
    if categoria_ids:
        q = q.where(Produto.categoria_id.in_(categoria_ids))
    if aplicar:
        q = q.with_for_update()
    mudancas = []
    for p in await db.scalars(q.order_by(Produto.nome, Produto.id)):
        bruto = p.preco * (100 + valor) / 100 if tipo == "pct" else p.preco + valor
        novo = arredondar_preco(bruto, arredondamento) if bruto > 0 else Decimal("0")
        if novo <= 0:
            raise ErroApi("reajuste_invalido", f"{p.nome} ficaria com preço zero ou negativo.", 422)
        if novo >= Decimal("10000000000"):
            raise ErroApi("reajuste_invalido", f"{p.nome} ficaria com preço alto demais.", 422)
        if novo == p.preco:
            continue
        mudancas.append(
            {"produto_id": str(p.id), "nome": p.nome, "de": str(p.preco), "para": str(novo)}
        )
        if aplicar:
            p.preco = novo
    return mudancas


# --- Duplicar ------------------------------------------------------------------------------


async def duplicar(db: AsyncSession, original: Produto) -> Produto:
    """Copia o produto com foto, adicionais, sugestões, ficha técnica e combo.
    Nasce indisponível: a loja ajusta nome e preço antes de vender."""
    loja_id = original.loja_id
    ordem = await db.scalar(
        select(func.max(Produto.ordem)).where(
            Produto.loja_id == loja_id, Produto.categoria_id == original.categoria_id
        )
    )
    sufixo = " (cópia)"
    copia = Produto(
        id=uuid.uuid4(),
        loja_id=loja_id,
        categoria_id=original.categoria_id,
        nome=original.nome[: 120 - len(sufixo)] + sufixo,
        descricao=original.descricao,
        preco=original.preco,
        unidade=original.unidade,
        setor_preparo=original.setor_preparo,
        disponivel=False,
        destaque=False,
        ordem=(ordem or 0) + 1,
        codigo=None,  # é único por loja
        fiscal=original.fiscal,
        traducoes=None,  # a tradução do nome não serviria para a cópia
        alergenos=list(original.alergenos or []),
        validade_horas=original.validade_horas,
        limite_dia=original.limite_dia,
        serve_pessoas=original.serve_pessoas,
        so_equipe=original.so_equipe,
        observacoes_rapidas=list(original.observacoes_rapidas or []),
    )
    db.add(copia)
    await db.flush()
    for modelo, coluna, campos in (
        (ProdutoGrupoAdicional, "produto_id", ("grupo_id", "ordem")),
        (Sugestao, "produto_id", ("produto_sugerido_id", "ordem")),
        (FichaTecnica, "produto_id", ("insumo_id", "quantidade")),
        (ComboItem, "combo_id", ("produto_id", "quantidade", "ordem")),
    ):
        for linha in await db.scalars(
            select(modelo).where(modelo.loja_id == loja_id, getattr(modelo, coluna) == original.id)
        ):
            db.add(
                modelo(
                    loja_id=loja_id,
                    **{coluna: copia.id},
                    **{c: getattr(linha, c) for c in campos},
                )
            )
    await db.flush()
    # Arquivo próprio: apagar um dos produtos não tira a foto do outro.
    arm = get_armazenamento()
    if original.foto_url and original.foto_thumb_url:
        grande = await arm.ler(original.foto_url)
        thumb = await arm.ler(original.foto_thumb_url)
        if grande and thumb:
            base = f"{loja_id}/produtos/{copia.id}-{uuid.uuid4().hex[:12]}"
            copia.foto_url = await arm.salvar(f"{base}-800.webp", grande, "image/webp")
            copia.foto_thumb_url = await arm.salvar(f"{base}-200.webp", thumb, "image/webp")
    return copia


# --- Planilha ------------------------------------------------------------------------------

COLUNAS = [
    "categoria",
    "nome",
    "descricao",
    "preco",
    "unidade",
    "setor",
    "codigo",
    "disponivel",
    "destaque",
]
OBRIGATORIAS = ("categoria", "nome", "preco")
MAX_LINHAS = 2000
MAX_BYTES = 2 * 1024 * 1024
_SIM = {"sim", "s", "1", "true", "x"}
_NAO = {"nao", "não", "n", "0", "false"}


async def exportar(db: AsyncSession, loja_id: uuid.UUID) -> str:
    linhas = await db.execute(
        select(Produto, Categoria.nome)
        .join(
            Categoria,
            (Categoria.loja_id == Produto.loja_id) & (Categoria.id == Produto.categoria_id),
        )
        .where(Produto.loja_id == loja_id)
        .order_by(Categoria.ordem, Categoria.nome, Produto.ordem, Produto.nome)
    )
    return para_csv(
        [
            {
                "categoria": categoria,
                "nome": p.nome,
                "descricao": p.descricao,
                "preco": str(p.preco),
                "unidade": p.unidade,
                "setor": p.setor_preparo,
                "codigo": p.codigo,
                "disponivel": "sim" if p.disponivel else "não",
                "destaque": "sim" if p.destaque else "não",
            }
            for p, categoria in linhas
        ],
        COLUNAS,
    )


@dataclass
class Importacao:
    criar: int = 0
    atualizar: int = 0
    iguais: int = 0
    categorias_novas: list[str] = field(default_factory=list)
    erros: list[dict[str, Any]] = field(default_factory=list)
    mudancas: list[dict[str, Any]] = field(default_factory=list)
    # Preços alterados, para o histórico: (produto, de, para).
    precos: list[tuple[Produto, Decimal, Decimal]] = field(default_factory=list)

    def erro(self, linha: int, mensagem: str) -> None:
        self.erros.append({"linha": linha, "mensagem": mensagem})


def _chave(texto: str) -> str:
    return " ".join(texto.split()).casefold()


def _sem_acento(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _celula(v: str | None) -> str:
    v = (v or "").strip()
    # Desfaz a proteção contra fórmula que a exportação põe.
    return v[1:] if v[:1] == "'" and v[1:2] in ("=", "+", "-", "@") else v


def _preco(texto: str) -> str:
    t = texto.replace("R$", "").replace("\xa0", "").replace(" ", "")
    return t.replace(".", "").replace(",", ".") if "," in t else t


def _bool(texto: str) -> bool:
    t = texto.casefold()
    if t in _SIM:
        return True
    if t in _NAO:
        return False
    raise ValueError(f"use sim ou não (veio “{texto}”)")


def ler_planilha(conteudo: bytes) -> list[tuple[int, dict[str, str]]]:
    if len(conteudo) > MAX_BYTES:
        raise ErroApi("arquivo_grande", "A planilha pode ter até 2 MB.", 413)
    try:
        texto = conteudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = conteudo.decode("cp1252", errors="replace")  # Excel antigo
    if "\x00" in texto:
        raise ErroApi(
            "planilha_invalida", "Envie um arquivo CSV (no Excel: Salvar como › CSV).", 422
        )
    primeira = texto.split("\n", 1)[0]
    separador = ";" if primeira.count(";") >= primeira.count(",") else ","
    try:
        linhas = list(csv.reader(io.StringIO(texto), delimiter=separador))
    except csv.Error:
        raise ErroApi("planilha_invalida", "Não consegui ler este CSV.", 422) from None
    cabecalho = (
        [_chave(c).replace("ç", "c").replace("ã", "a").replace("ó", "o") for c in linhas[0]]
        if linhas
        else []
    )
    apelidos = {"codigo interno": "codigo", "setor_preparo": "setor", "setor de preparo": "setor"}
    cabecalho = [_sem_acento(_chave(c)) for c in linhas[0]] if linhas else []
    cabecalho = [apelidos.get(c, c) for c in cabecalho]
    faltando = [c for c in OBRIGATORIAS if c not in cabecalho]
    if faltando:
        raise ErroApi(
            "planilha_invalida",
            f"Faltou a coluna {', '.join(faltando)}. Baixe a planilha atual e use como modelo.",
            422,
        )
    saida = [
        (n, {c: _celula(v) for c, v in zip(cabecalho, linha, strict=False) if c in COLUNAS})
        for n, linha in enumerate(linhas[1:], start=2)
        if any(v.strip() for v in linha)
    ]
    if not saida:
        raise ErroApi("planilha_vazia", "A planilha não tem nenhum produto.", 422)
    if len(saida) > MAX_LINHAS:
        raise ErroApi("planilha_grande", f"Envie até {MAX_LINHAS} produtos por vez.", 422)
    return saida


def _dados(linha: dict[str, str]) -> dict[str, Any]:
    """Campos informados na linha. Célula vazia mantém o que já está no cadastro."""
    d: dict[str, Any] = {"nome": " ".join(linha.get("nome", "").split())}
    if not d["nome"]:
        raise ValueError("falta o nome do produto")
    if not linha.get("preco"):
        raise ValueError("falta o preço")
    d["preco"] = _preco(linha["preco"])
    if linha.get("descricao"):
        d["descricao"] = linha["descricao"]
    if linha.get("codigo"):
        d["codigo"] = linha["codigo"]
    if linha.get("unidade"):
        d["unidade"] = linha["unidade"].casefold()
    if linha.get("setor"):
        d["setor_preparo"] = _sem_acento(linha["setor"].casefold())
    for campo in ("disponivel", "destaque"):
        if linha.get(campo):
            d[campo] = _bool(linha[campo])
    return d


_NOME_CAMPO = {
    "preco": "preço",
    "unidade": "unidade (use un ou kg)",
    "setor_preparo": "setor (use cozinha, chapa, bar, balcao ou nenhum)",
    "codigo": "código",
    "descricao": "descrição",
}


async def importar(
    db: AsyncSession, loja_id: uuid.UUID, conteudo: bytes, *, aplicar: bool
) -> Importacao:
    """Cria e atualiza produtos; nunca apaga. Acha o produto pelo código e, sem
    código igual, por categoria e nome. Com qualquer erro, nada é gravado."""
    linhas = ler_planilha(conteudo)
    r = Importacao()
    categorias = {
        _chave(c.nome): c
        for c in await db.scalars(
            select(Categoria).where(Categoria.loja_id == loja_id).order_by(Categoria.ordem.desc())
        )
    }
    produtos = list(
        await db.scalars(select(Produto).where(Produto.loja_id == loja_id).with_for_update())
    )
    por_codigo = {p.codigo: p for p in produtos if p.codigo}
    por_nome = {(p.categoria_id, _chave(p.nome)): p for p in produtos}
    ordem_categoria = max((c.ordem for c in categorias.values()), default=-1)
    ordem_produto = Counter({c.id: -1 for c in categorias.values()})
    for p in produtos:
        ordem_produto[p.categoria_id] = max(ordem_produto[p.categoria_id], p.ordem)
    vistos: dict[Any, int] = {}
    novos: list[Produto] = []
    alteracoes: list[tuple[Produto, dict[str, Any]]] = []

    for n, linha in linhas:
        nome_categoria = " ".join(linha.get("categoria", "").split())
        if not nome_categoria or len(nome_categoria) > 80:
            r.erro(n, "categoria vazia ou com mais de 80 letras")
            continue
        try:
            dados = _dados(linha)
            valido = ProdutoCriar.model_validate({"categoria_id": uuid.uuid4(), **dados})
        except ValidationError as e:
            campo = str(e.errors()[0]["loc"][0])
            r.erro(n, f"{_NOME_CAMPO.get(campo, campo)}: valor inválido")
            continue
        except ValueError as e:
            r.erro(n, str(e))
            continue
        dados = {c: getattr(valido, c) for c in dados}

        categoria = categorias.get(_chave(nome_categoria))
        if categoria is None:
            ordem_categoria += 1
            categoria = Categoria(
                id=uuid.uuid4(), loja_id=loja_id, nome=nome_categoria, ordem=ordem_categoria
            )
            categorias[_chave(nome_categoria)] = categoria
            ordem_produto[categoria.id] = -1
            r.categorias_novas.append(nome_categoria)
            if aplicar:
                db.add(categoria)

        codigo = dados.get("codigo")
        existente = (por_codigo.get(codigo) if codigo else None) or por_nome.get(
            (categoria.id, _chave(dados["nome"]))
        )
        repetida = next(
            (
                vistos[k]
                for k in (
                    ("p", existente.id if existente else None),
                    ("c", codigo),
                    ("n", categoria.id, _chave(dados["nome"])),
                )
                if k[1] is not None and k in vistos
            ),
            None,
        )
        if repetida is not None:
            r.erro(n, f"produto repetido (igual à linha {repetida})")
            continue
        if existente:
            vistos[("p", existente.id)] = n
        if codigo:
            vistos[("c", codigo)] = n
        vistos[("n", categoria.id, _chave(dados["nome"]))] = n

        if existente is None:
            r.criar += 1
            r.mudancas.append({"linha": n, "acao": "criar", "nome": dados["nome"], "campos": []})
            ordem_produto[categoria.id] += 1
            novos.append(
                Produto(
                    loja_id=loja_id,
                    categoria_id=categoria.id,
                    ordem=ordem_produto[categoria.id],
                    **dados,
                )
            )
            continue
        mudou = {c: v for c, v in dados.items() if getattr(existente, c) != v}
        if existente.categoria_id != categoria.id:
            mudou["categoria_id"] = categoria.id
        if not mudou:
            r.iguais += 1
            continue
        r.atualizar += 1
        r.mudancas.append(
            {
                "linha": n,
                "acao": "atualizar",
                "nome": dados["nome"],
                "campos": [
                    f"preço de {existente.preco} para {v}".replace(".", ",")
                    if c == "preco"
                    else {"categoria_id": "categoria", "setor_preparo": "setor"}.get(
                        c, _NOME_CAMPO.get(c, c)
                    )
                    for c, v in mudou.items()
                ],
            }
        )
        alteracoes.append((existente, mudou))
        if "preco" in mudou:
            r.precos.append((existente, existente.preco, mudou["preco"]))

    if aplicar and not r.erros:
        await db.flush()  # categorias novas antes dos produtos
        for produto, mudou in alteracoes:
            for campo, v in mudou.items():
                setattr(produto, campo, v)
            if "disponivel" in mudou:
                produto.esgotado_auto, produto.volta_em = False, None
        db.add_all(novos)
        await db.flush()
    return r
