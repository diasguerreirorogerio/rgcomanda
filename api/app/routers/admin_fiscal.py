"""Admin: NFC-e (configuração do emissor e notas emitidas)."""

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import DocumentoFiscal, Loja
from app.perfis import AREAS
from app.services import nfce
from app.services.cifra import cifrar
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/admin/fiscal", tags=["admin"])

admin = exigir_perfil(*AREAS["admin"])


class Caminhos(BaseModel):
    caminho_emitir: str = Field(default="", max_length=200)
    caminho_consultar: str = Field(default="", max_length=200)
    caminho_cancelar: str = Field(default="", max_length=200)


class ConfigFiscal(BaseModel):
    ativo: bool
    provedor: Literal["fake", "apinotas"] = "fake"
    ambiente: Literal["homologacao", "producao"] = "homologacao"
    serie: int = Field(default=1, ge=1, le=999)
    emitir_auto: bool = True
    ncm: str = Field(default="21069090", pattern=r"^\d{8}$")
    cfop: str = Field(default="5102", pattern=r"^\d{4}$")
    csosn: str = Field(default="102", pattern=r"^\d{3}$")
    url: str = Field(default="", max_length=300)
    caminhos: Caminhos = Field(default_factory=Caminhos)
    # Só substitui o gravado quando vier preenchido.
    token: str = Field(default="", max_length=500)

    @field_validator("url", "token")
    @classmethod
    def _limpar(cls, v: str) -> str:
        return v.strip()


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.scalar(select(Loja).where(Loja.id == ator.loja_id).with_for_update())
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


def _saida(loja: Loja) -> dict[str, Any]:
    cfg = nfce.config_fiscal(loja)
    caminhos = {**Caminhos().model_dump(), **(cfg.get("caminhos") or {})}
    s = get_settings()
    return {
        **{k: cfg[k] for k in ConfigFiscal.model_fields if k not in ("token", "caminhos")},
        "caminhos": caminhos,
        "token_definido": bool(cfg.get("token")) or bool(s.apinotas_token),
        "url_padrao": s.apinotas_url,
        "cnpj": loja.cnpj or "",
    }


@router.get("")
async def ver(
    ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return _saida(await _loja(db, ator))


@router.put("")
async def salvar(
    entrada: ConfigFiscal, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    s = get_settings()
    if entrada.ativo and entrada.provedor == "fake" and entrada.ambiente == "producao":
        raise ErroApi("emissor_de_teste", "O emissor de teste não emite em produção.", 422)
    if entrada.ativo and entrada.provedor == "apinotas" and not (entrada.url or s.apinotas_url):
        raise ErroApi("sem_url", "Informe o endereço da ApiNotas.", 422)
    loja = await _loja(db, ator)
    if entrada.ativo and entrada.ambiente == "producao" and not loja.cnpj:
        raise ErroApi("sem_cnpj", "Cadastre o CNPJ da loja antes de emitir em produção.", 422)
    atual = nfce.config_fiscal(loja)
    dados = entrada.model_dump(mode="json", exclude={"token"})
    dados["token"] = cifrar({"token": entrada.token}) if entrada.token else atual.get("token", "")
    loja.config = {**(loja.config or {}), "fiscal": dados}
    await db.commit()
    await db.refresh(loja)
    return _saida(loja)


@router.get("/notas")
async def listar(
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
    status: str | None = Query(default=None, max_length=12),
    limite: int = Query(default=50, ge=1, le=200),
) -> list[dict[str, Any]]:
    q = select(DocumentoFiscal).where(DocumentoFiscal.loja_id == ator.loja_id)
    if status:
        q = q.where(DocumentoFiscal.status == status)
    docs = await db.scalars(q.order_by(DocumentoFiscal.criado_em.desc()).limit(limite))
    return [nfce.nota_saida(d) for d in docs]  # type: ignore[misc]


async def _nota(db: AsyncSession, ator: Principal, nota_id: uuid.UUID) -> DocumentoFiscal:
    doc = await db.scalar(
        select(DocumentoFiscal)
        .where(DocumentoFiscal.loja_id == ator.loja_id, DocumentoFiscal.id == nota_id)
        .with_for_update()
    )
    if doc is None:
        raise ErroApi("nao_encontrado", "Nota não encontrada.", 404)
    return doc


@router.post("/notas/{nota_id}/reemitir")
async def reemitir(
    nota_id: uuid.UUID, ator: Principal = Depends(admin), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Nota rejeitada ou com erro: gera uma nova tentativa (depois de corrigir o cadastro)."""
    doc = await _nota(db, ator, nota_id)
    if doc.status not in ("rejeitada", "erro", "pendente"):
        raise ErroApi("nao_reemitivel", "Esta nota não precisa ser emitida de novo.", 409)
    loja = await _loja(db, ator)
    if doc.status == "pendente":
        await nfce.emitir(db, loja, doc)
    else:
        from app.services.atendimento import obter_sessao

        sessao = await obter_sessao(db, ator.loja_id, doc.sessao_id)
        novo = await nfce.enfileirar(db, loja, sessao, forcar=True)
        if novo is None:
            raise ErroApi("nfce_desligada", "A emissão de NFC-e não está ligada.", 409)
        doc = await nfce.emitir(db, loja, novo)
    await db.commit()
    return nfce.nota_saida(doc)  # type: ignore[return-value]


class Cancelamento(BaseModel):
    # A SEFAZ exige justificativa de 15 a 255 caracteres.
    motivo: str = Field(min_length=15, max_length=255)


@router.post("/notas/{nota_id}/cancelar")
async def cancelar(
    nota_id: uuid.UUID,
    entrada: Cancelamento,
    ator: Principal = Depends(admin),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    doc = await _nota(db, ator, nota_id)
    loja = await _loja(db, ator)
    await nfce.cancelar(db, loja, doc, entrada.motivo.strip(), ator.usuario_id)
    await db.commit()
    return nfce.nota_saida(doc)  # type: ignore[return-value]
