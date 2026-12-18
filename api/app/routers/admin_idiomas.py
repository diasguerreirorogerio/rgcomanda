"""Admin: cardápio em inglês e espanhol (dono, gerente).

- `GET/PUT /admin/idiomas`: quais idiomas o cliente pode escolher e a
  mensagem de boas-vindas em cada um.
- `GET /admin/traducoes`: tudo o que tem nome (categorias, produtos, grupos e
  opções de adicionais) com o texto em português e as traduções.
- `PUT /admin/traducoes`: grava as traduções de vários itens de uma vez.
  O que ficar sem tradução aparece em português para o cliente.
"""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Categoria, GrupoAdicional, Loja, OpcaoAdicional, Produto
from app.perfis import AREAS
from app.services.cardapio import IDIOMAS, config_idiomas, invalidar_cache
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin", tags=["admin: idiomas"])
admin = exigir_perfil(*AREAS["admin"])

MODELOS: dict[str, Any] = {
    "categoria": Categoria,
    "produto": Produto,
    "grupo": GrupoAdicional,
    "opcao": OpcaoAdicional,
}
Idioma = Literal["en", "es"]


class ConfigIdiomas(BaseModel):
    ativos: list[Idioma] = Field(default_factory=list, max_length=4)
    boas_vindas: dict[Idioma, str] = Field(default_factory=dict)

    @field_validator("ativos")
    @classmethod
    def _unicos(cls, v: list[str]) -> list[str]:
        return [i for i in IDIOMAS if i in v]

    @field_validator("boas_vindas")
    @classmethod
    def _textos(cls, v: dict[str, str]) -> dict[str, str]:
        limpo = {k: " ".join(t.split()) for k, t in v.items()}
        if any(len(t) > 300 for t in limpo.values()):
            raise ValueError("A mensagem de boas-vindas vai até 300 caracteres.")
        return {k: t for k, t in limpo.items() if t}


@router.get("/idiomas")
async def ver_idiomas(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await db.get(Loja, ator.loja_id)
    assert loja is not None
    return config_idiomas(loja)


@router.put("/idiomas")
async def salvar_idiomas(
    entrada: ConfigIdiomas, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja = await db.scalar(select(Loja).where(Loja.id == ator.loja_id).with_for_update())
    assert loja is not None
    loja.config = {**(loja.config or {}), "idiomas": entrada.model_dump(mode="json")}
    await db.commit()
    await invalidar_cache(loja.id)
    return config_idiomas(loja)


class Texto(BaseModel):
    nome: str | None = Field(default=None, max_length=120)
    descricao: str | None = Field(default=None, max_length=500)

    @field_validator("nome", "descricao")
    @classmethod
    def _limpar(cls, v: str | None) -> str | None:
        v = " ".join((v or "").split())
        return v or None


class TraducaoItem(BaseModel):
    tipo: Literal["categoria", "produto", "grupo", "opcao"]
    id: uuid.UUID
    en: Texto | None = None
    es: Texto | None = None


class TraducoesEntrada(BaseModel):
    itens: list[TraducaoItem] = Field(min_length=1, max_length=1000)


def _item(tipo: str, obj: Any, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    tr = obj.traducoes or {}
    return {
        "tipo": tipo,
        "id": str(obj.id),
        "nome": obj.nome,
        "descricao": getattr(obj, "descricao", None),
        "en": tr.get("en") or {},
        "es": tr.get("es") or {},
        **(extra or {}),
    }


@router.get("/traducoes")
async def listar_traducoes(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    loja_id = ator.loja_id
    categorias = await db.scalars(
        select(Categoria)
        .where(Categoria.loja_id == loja_id)
        .order_by(Categoria.ordem, Categoria.nome)
    )
    produtos = await db.scalars(
        select(Produto).where(Produto.loja_id == loja_id).order_by(Produto.ordem, Produto.nome)
    )
    grupos = list(
        await db.scalars(
            select(GrupoAdicional)
            .where(GrupoAdicional.loja_id == loja_id)
            .order_by(GrupoAdicional.nome)
        )
    )
    nome_grupo = {g.id: g.nome for g in grupos}
    opcoes = await db.scalars(
        select(OpcaoAdicional)
        .where(OpcaoAdicional.loja_id == loja_id)
        .order_by(OpcaoAdicional.ordem, OpcaoAdicional.nome)
    )
    return {
        "categorias": [_item("categoria", c) for c in categorias],
        "produtos": [_item("produto", p, {"categoria_id": str(p.categoria_id)}) for p in produtos],
        "grupos": [_item("grupo", g) for g in grupos],
        "opcoes": [
            _item("opcao", o, {"grupo_id": str(o.grupo_id), "grupo": nome_grupo.get(o.grupo_id)})
            for o in opcoes
        ],
    }


@router.put("/traducoes")
async def salvar_traducoes(
    entrada: TraducoesEntrada, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    por_tipo: dict[str, list[TraducaoItem]] = {}
    for item in entrada.itens:
        por_tipo.setdefault(item.tipo, []).append(item)
    salvos = 0
    for tipo, itens in por_tipo.items():
        modelo = MODELOS[tipo]
        objetos = {
            o.id: o
            for o in await db.scalars(
                select(modelo).where(
                    modelo.loja_id == ator.loja_id, modelo.id.in_([i.id for i in itens])
                )
            )
        }
        for item in itens:
            obj = objetos.get(item.id)
            if obj is None:
                raise ErroApi(
                    "nao_encontrado", "Item do cardápio não encontrado.", 404, {"id": str(item.id)}
                )
            tr = dict(obj.traducoes or {})
            for idioma in IDIOMAS:
                texto = getattr(item, idioma)
                if texto is None:
                    continue
                campos = texto.model_dump(exclude_none=True)
                if tipo != "produto":  # só o produto tem descrição
                    campos.pop("descricao", None)
                if campos:
                    tr[idioma] = campos
                else:
                    tr.pop(idioma, None)
            obj.traducoes = tr or None
            salvos += 1
    await db.commit()
    await invalidar_cache(ator.loja_id)
    return {"salvos": salvos}
