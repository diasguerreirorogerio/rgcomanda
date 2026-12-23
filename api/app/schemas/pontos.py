import uuid
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

TipoPonto = Literal["mesa", "balcao", "totem"]


def _limpar(v: str) -> str:
    v = " ".join(v.split())
    if not v:
        raise ValueError("não pode ficar vazio")
    return v


def _ambiente(v: str | None) -> str | None:
    return " ".join((v or "").split()) or None


Ambiente = Annotated[str | None, Field(max_length=40), AfterValidator(_ambiente)]


class PontoCriar(BaseModel):
    tipo: TipoPonto = "mesa"
    identificador: str = Field(min_length=1, max_length=40)
    ativo: bool = True
    ambiente: Ambiente = None
    lugares: int | None = Field(default=None, ge=1, le=99)

    @field_validator("identificador")
    @classmethod
    def _ident(cls, v: str) -> str:
        return _limpar(v)


class PontoAtualizar(BaseModel):
    tipo: TipoPonto | None = None
    identificador: str | None = Field(default=None, min_length=1, max_length=40)
    ativo: bool | None = None
    ambiente: Ambiente = None  # vazio tira a mesa do ambiente
    lugares: int | None = Field(default=None, ge=1, le=99)

    @field_validator("identificador")
    @classmethod
    def _ident(cls, v: str | None) -> str | None:
        return None if v is None else _limpar(v)


class PontoLote(BaseModel):
    """Cria vários de uma vez: prefixo "Mesa", 1 a 20 → "Mesa 01" … "Mesa 20"."""

    tipo: TipoPonto = "mesa"
    prefixo: str = Field(default="Mesa", min_length=1, max_length=30)
    inicio: int = Field(ge=0, le=9999)
    fim: int = Field(ge=0, le=9999)
    ambiente: Ambiente = None
    lugares: int | None = Field(default=None, ge=1, le=99)

    @model_validator(mode="after")
    def _faixa(self) -> "PontoLote":
        if self.fim < self.inicio:
            raise ValueError("fim deve ser maior ou igual ao início")
        if self.fim - self.inicio >= 200:
            raise ValueError("no máximo 200 pontos por vez")
        self.prefixo = _limpar(self.prefixo)
        return self

    def identificadores(self) -> list[str]:
        largura = max(2, len(str(self.fim)))
        return [f"{self.prefixo} {n:0{largura}d}" for n in range(self.inicio, self.fim + 1)]


class PontoSaida(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tipo: str
    identificador: str
    qr_token: str
    ativo: bool
    ambiente: str | None = None
    lugares: int | None = None
    url: str = ""
