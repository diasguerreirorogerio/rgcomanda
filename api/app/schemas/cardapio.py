import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.comum import Dinheiro

Setor = Literal["cozinha", "chapa", "bar", "balcao", "nenhum"]
Unidade = Literal["un", "kg"]
# Alérgenos ("contém") e restrições atendidas ("é"), na ordem em que aparecem.
ALERGENOS: dict[str, str] = {
    "gluten": "Contém glúten",
    "lactose": "Contém lactose",
    "leite": "Contém leite",
    "ovo": "Contém ovo",
    "soja": "Contém soja",
    "amendoim": "Contém amendoim",
    "castanhas": "Contém castanhas",
    "peixe": "Contém peixe",
    "crustaceos": "Contém crustáceos",
    "gergelim": "Contém gergelim",
    "vegano": "Vegano",
    "vegetariano": "Vegetariano",
    "sem_acucar": "Sem açúcar",
    "picante": "Picante",
}
Alergeno = Literal[
    "gluten",
    "lactose",
    "leite",
    "ovo",
    "soja",
    "amendoim",
    "castanhas",
    "peixe",
    "crustaceos",
    "gergelim",
    "vegano",
    "vegetariano",
    "sem_acucar",
    "picante",
]


def _alergenos(v: list[str] | None) -> list[str] | None:
    """Sem repetição e na ordem da lista oficial."""
    if v is None:
        return None
    return [a for a in ALERGENOS if a in set(v)]


def _observacoes(v: list[str] | None) -> list[str] | None:
    """Sem espaços sobrando, vazios nem repetidos (o texto cabe na observação do item)."""
    if v is None:
        return None
    vistos: dict[str, str] = {}
    for t in v:
        t = " ".join(t.split())
        if len(t) > 40:
            raise ValueError("cada observação rápida tem até 40 caracteres")
        if t:
            vistos.setdefault(t.lower(), t)
    return list(vistos.values())


_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class HorarioDisponivel(BaseModel):
    """Janela em que a categoria aparece. `fim` < `inicio` atravessa a meia-noite.
    `dias`: 0 = segunda … 6 = domingo; ausente = todos os dias."""

    inicio: str = Field(examples=["06:00"])
    fim: str = Field(examples=["11:00"])
    dias: list[int] | None = None

    @field_validator("inicio", "fim")
    @classmethod
    def _hora(cls, v: str) -> str:
        if not _HORA.match(v):
            raise ValueError("use o formato HH:MM")
        return v

    @field_validator("dias")
    @classmethod
    def _dias(cls, v: list[int] | None) -> list[int] | None:
        if v is None:
            return None
        if not v or any(d < 0 or d > 6 for d in v):
            raise ValueError("dias devem estar entre 0 (segunda) e 6 (domingo)")
        return sorted(set(v))

    @model_validator(mode="after")
    def _janela(self) -> "HorarioDisponivel":
        if self.inicio == self.fim:
            raise ValueError("início e fim não podem ser iguais")
        return self


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def _limpar(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    return v or None


# --- Categoria -----------------------------------------------------------------


class CategoriaCriar(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    ativo: bool = True
    horario_disponivel: HorarioDisponivel | None = None


class CategoriaAtualizar(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=80)
    ativo: bool | None = None
    horario_disponivel: HorarioDisponivel | None = None


class CategoriaSaida(_Base):
    id: uuid.UUID
    nome: str
    ordem: int
    ativo: bool
    horario_disponivel: HorarioDisponivel | None
    total_produtos: int = 0


# --- Produto -------------------------------------------------------------------


class ProdutoFiscal(BaseModel):
    """Dados tributários da NFC-e (vazio: usa o padrão da loja)."""

    ncm: str | None = Field(default=None, pattern=r"^\d{8}$")
    cfop: str | None = Field(default=None, pattern=r"^\d{4}$")
    csosn: str | None = Field(default=None, pattern=r"^\d{3}$")
    cest: str | None = Field(default=None, pattern=r"^\d{7}$")

    @field_validator("ncm", "cfop", "csosn", "cest", mode="before")
    @classmethod
    def _vazio(cls, v: object) -> object:
        return v.strip() or None if isinstance(v, str) else v


class ProdutoCriar(BaseModel):
    categoria_id: uuid.UUID
    nome: str = Field(min_length=1, max_length=120)
    descricao: str | None = Field(default=None, max_length=1000)
    preco: Dinheiro
    unidade: Unidade = "un"
    setor_preparo: Setor = "cozinha"
    disponivel: bool = True
    destaque: bool = False
    so_equipe: bool = False
    codigo: str | None = Field(default=None, max_length=30)
    fiscal: ProdutoFiscal | None = None
    alergenos: list[Alergeno] = Field(default_factory=list, max_length=20)
    validade_horas: int | None = Field(default=None, ge=1, le=24 * 90)
    limite_dia: int | None = Field(default=None, ge=1, le=99999)
    serve_pessoas: int | None = Field(default=None, ge=1, le=50)
    preco_agendado: Dinheiro | None = None
    preco_agendado_em: date | None = None
    observacoes_rapidas: list[str] = Field(default_factory=list, max_length=8)

    _limpar = field_validator("descricao", "codigo")(_limpar)
    _ordenar = field_validator("alergenos")(_alergenos)
    _rapidas = field_validator("observacoes_rapidas")(_observacoes)


class ProdutoAtualizar(BaseModel):
    categoria_id: uuid.UUID | None = None
    nome: str | None = Field(default=None, min_length=1, max_length=120)
    descricao: str | None = Field(default=None, max_length=1000)
    preco: Dinheiro | None = None
    unidade: Unidade | None = None
    setor_preparo: Setor | None = None
    disponivel: bool | None = None
    destaque: bool | None = None
    so_equipe: bool | None = None
    codigo: str | None = Field(default=None, max_length=30)
    fiscal: ProdutoFiscal | None = None
    alergenos: list[Alergeno] | None = Field(default=None, max_length=20)
    validade_horas: int | None = Field(default=None, ge=1, le=24 * 90)
    limite_dia: int | None = Field(default=None, ge=1, le=99999)
    serve_pessoas: int | None = Field(default=None, ge=1, le=50)
    preco_agendado: Dinheiro | None = None
    preco_agendado_em: date | None = None
    observacoes_rapidas: list[str] | None = Field(default=None, max_length=8)

    _limpar = field_validator("descricao", "codigo")(_limpar)
    _ordenar = field_validator("alergenos")(_alergenos)
    _rapidas = field_validator("observacoes_rapidas")(_observacoes)


class ProdutoSaida(_Base):
    id: uuid.UUID
    categoria_id: uuid.UUID
    nome: str
    descricao: str | None
    preco: Decimal
    unidade: str
    foto_url: str | None
    foto_thumb_url: str | None
    setor_preparo: str
    disponivel: bool
    destaque: bool
    so_equipe: bool = False
    ordem: int
    codigo: str | None
    fiscal: dict[str, Any] | None = None
    alergenos: list[str] = []
    validade_horas: int | None = None
    limite_dia: int | None = None
    serve_pessoas: int | None = None
    preco_agendado: Decimal | None = None
    preco_agendado_em: date | None = None
    observacoes_rapidas: list[str] = []
    # Esgotado só por hoje: quando volta sozinho.
    volta_em: datetime | None = None


class ProdutoDetalhe(ProdutoSaida):
    grupo_ids: list[uuid.UUID] = []
    sugestao_ids: list[uuid.UUID] = []


class Ids(BaseModel):
    ids: list[uuid.UUID] = Field(max_length=500)

    @field_validator("ids")
    @classmethod
    def _sem_repeticao(cls, v: list[uuid.UUID]) -> list[uuid.UUID]:
        if len(set(v)) != len(v):
            raise ValueError("a lista tem itens repetidos")
        return v


class OrdemProdutos(Ids):
    categoria_id: uuid.UUID


# --- Adicionais ----------------------------------------------------------------


class OpcaoCriar(BaseModel):
    nome: str = Field(min_length=1, max_length=80)
    preco_extra: Dinheiro = Decimal("0")
    disponivel: bool = True


class OpcaoAtualizar(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=80)
    preco_extra: Dinheiro | None = None
    disponivel: bool | None = None


class OpcaoSaida(_Base):
    id: uuid.UUID
    grupo_id: uuid.UUID
    nome: str
    preco_extra: Decimal
    disponivel: bool
    ordem: int


def _regras_escolha(min_e: int, max_e: int) -> None:
    if max_e < 1:
        raise ValueError("o máximo de escolhas deve ser pelo menos 1")
    if max_e < min_e:
        raise ValueError("o máximo de escolhas não pode ser menor que o mínimo")


class GrupoCriar(BaseModel):
    """`obrigatorio` é derivado: obrigatório ⇔ mínimo ≥ 1. Marcar obrigatório
    com mínimo 0 sobe o mínimo para 1."""

    nome: str = Field(min_length=1, max_length=80)
    min_escolhas: int = Field(default=0, ge=0, le=50)
    max_escolhas: int = Field(default=1, ge=1, le=50)
    obrigatorio: bool = False
    opcoes: list[OpcaoCriar] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def _coerente(self) -> "GrupoCriar":
        if self.obrigatorio and self.min_escolhas == 0:
            self.min_escolhas = 1
        self.obrigatorio = self.min_escolhas >= 1
        _regras_escolha(self.min_escolhas, self.max_escolhas)
        return self


class GrupoAtualizar(BaseModel):
    nome: str | None = Field(default=None, min_length=1, max_length=80)
    min_escolhas: int | None = Field(default=None, ge=0, le=50)
    max_escolhas: int | None = Field(default=None, ge=1, le=50)
    obrigatorio: bool | None = None


class GrupoSaida(_Base):
    id: uuid.UUID
    nome: str
    min_escolhas: int
    max_escolhas: int
    obrigatorio: bool
    opcoes: list[OpcaoSaida] = []
    total_produtos: int = 0
