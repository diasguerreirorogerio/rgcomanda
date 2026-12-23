"""Caixa: turno, sangria/suprimento, contas abertas, pagamentos, divisão,
taxa, desconto e fechamento (regra 6.3)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import (
    CaixaTurno,
    Loja,
    MovimentoCaixa,
    Pagamento,
    PontoAtendimento,
    Sessao,
    Usuario,
)
from app.models.atendimento import STATUS_SESSAO_ATIVA
from app.perfis import AREAS, no_minimo
from app.schemas.comum import Dinheiro
from app.services import caixa as svc
from app.services import fidelidade, nfce, pix, promocoes, tef
from app.services.atendimento import obter_sessao
from app.services.pagamento.base import ErroPsp
from app.services.pagamento.fake import FakePixProvider
from app.services.pedido import sessao_saida
from app.tenancy import Principal, db_loja, exigir_perfil

router = APIRouter(prefix="/caixa", tags=["caixa"])
operador = exigir_perfil(*AREAS["caixa"])
gerente = exigir_perfil(*no_minimo("gerente"))


async def _loja(db: AsyncSession, ator: Principal) -> Loja:
    loja = await db.get(Loja, ator.loja_id)
    if loja is None:
        raise ErroApi("nao_encontrado", "Loja não encontrada.", 404)
    return loja


def _texto(minimo: int = 3):  # type: ignore[no-untyped-def]
    def _limpar(v: str) -> str:
        v = " ".join(v.split())
        if len(v) < minimo:
            raise ValueError("Informe o motivo.")
        return v

    return _limpar


# --- Turno -------------------------------------------------------------------------------


async def _nomes(db: AsyncSession, ids: set[uuid.UUID | None]) -> dict[uuid.UUID, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    linhas = await db.execute(select(Usuario.id, Usuario.nome).where(Usuario.id.in_(ids)))
    return dict(linhas.all())


async def _turno_saida(db: AsyncSession, turno: CaixaTurno) -> dict[str, Any]:
    movs = list(
        await db.scalars(
            select(MovimentoCaixa)
            .where(MovimentoCaixa.loja_id == turno.loja_id, MovimentoCaixa.turno_id == turno.id)
            .order_by(MovimentoCaixa.criado_em)
        )
    )
    nomes = await _nomes(db, {turno.aberto_por, turno.fechado_por, *(m.usuario_id for m in movs)})
    if turno.status == "fechado" and turno.resumo:
        resumo = turno.resumo
    else:
        resumo = await svc.resumo_turno(db, turno)
    sugerida = None
    if turno.status == "aberto":
        loja = await db.scalar(select(Loja).where(Loja.id == turno.loja_id))
        sugerida = svc.sangria_sugerida(loja, turno, Decimal(resumo["dinheiro_esperado"]))
    return {
        "id": str(turno.id),
        "status": turno.status,
        "aberto_em": turno.aberto_em.isoformat(),
        "aberto_por": nomes.get(turno.aberto_por),
        "fechado_em": turno.fechado_em.isoformat() if turno.fechado_em else None,
        "fechado_por": nomes.get(turno.fechado_por),
        "valor_abertura": str(turno.valor_abertura),
        "valor_contado": str(turno.valor_contado) if turno.valor_contado is not None else None,
        "diferenca": str(turno.diferenca) if turno.diferenca is not None else None,
        "resumo": resumo,
        # Gaveta acima do limite da loja: quanto retirar para voltar ao fundo.
        "sangria_sugerida": str(sugerida) if sugerida is not None else None,
        "movimentos": [
            {
                "id": str(m.id),
                "tipo": m.tipo,
                "valor": str(m.valor),
                "motivo": m.motivo,
                "usuario": nomes.get(m.usuario_id),
                "criado_em": m.criado_em.isoformat(),
            }
            for m in movs
        ],
    }


@router.get("/turnos/atual")
async def turno_atual(
    ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any] | None:
    """O turno aberto de quem está logado (cada operador tem a própria gaveta)."""
    turno = await svc.turno_aberto(db, ator.loja_id, ator.usuario_id)
    return await _turno_saida(db, turno) if turno else None


@router.get("/turnos/abertos")
async def turnos_abertos(
    ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    """Todos os caixas abertos agora na loja (um por operador)."""
    return [await _turno_saida(db, t) for t in await svc.turnos_abertos(db, ator.loja_id)]


@router.get("/turnos")
async def listar_turnos(
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
    dias: int = Query(default=7, ge=1, le=90),
) -> list[dict[str, Any]]:
    desde = datetime.now(UTC) - timedelta(days=dias)
    turnos = await db.scalars(
        select(CaixaTurno)
        .where(CaixaTurno.loja_id == ator.loja_id, CaixaTurno.aberto_em >= desde)
        .order_by(CaixaTurno.aberto_em.desc())
    )
    return [await _turno_saida(db, t) for t in turnos]


@router.get("/turnos/{turno_id}")
async def detalhar_turno(
    turno_id: uuid.UUID, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    turno = await db.scalar(
        select(CaixaTurno).where(CaixaTurno.loja_id == ator.loja_id, CaixaTurno.id == turno_id)
    )
    if turno is None:
        raise ErroApi("nao_encontrado", "Turno não encontrado.", 404)
    return await _turno_saida(db, turno)


class AbrirTurno(BaseModel):
    valor_abertura: Dinheiro


@router.post("/turnos", status_code=201)
async def abrir_turno(
    entrada: AbrirTurno, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    turno = await svc.abrir_turno(
        db, loja_id=ator.loja_id, valor_abertura=entrada.valor_abertura, usuario_id=ator.usuario_id
    )
    return await _turno_saida(db, turno)


class FecharTurno(BaseModel):
    valor_contado: Dinheiro
    # Contagem por nota e moeda: {"50.00": 3, "0.25": 8}. Opcional.
    cedulas: dict[Decimal, Annotated[int, Field(ge=0, le=9999)]] | None = Field(
        default=None, max_length=20
    )


@router.post("/turnos/{turno_id}/fechar")
async def fechar_turno(
    turno_id: uuid.UUID,
    entrada: FecharTurno,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    turno = await svc.fechar_turno(
        db,
        loja_id=ator.loja_id,
        turno_id=turno_id,
        valor_contado=entrada.valor_contado,
        cedulas=entrada.cedulas,
        usuario_id=ator.usuario_id,
        fecha_de_outros=ator.perfil in no_minimo("gerente"),
    )
    return await _turno_saida(db, turno)


class Movimento(BaseModel):
    tipo: Literal["sangria", "suprimento"]
    valor: Dinheiro
    motivo: str = Field(max_length=200)

    _motivo = field_validator("motivo")(_texto())

    @field_validator("valor")
    @classmethod
    def _positivo(cls, v: Decimal) -> Decimal:
        if v <= 0:
            raise ValueError("Informe um valor maior que zero.")
        return v


@router.post("/movimentos", status_code=201)
async def movimentar(
    entrada: Movimento, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    await svc.movimentar(
        db,
        loja_id=ator.loja_id,
        tipo=entrada.tipo,
        valor=entrada.valor,
        motivo=entrada.motivo,
        usuario_id=ator.usuario_id,
    )
    turno = await svc.exigir_turno(db, ator.loja_id, ator.usuario_id)
    return await _turno_saida(db, turno)


# --- Contas --------------------------------------------------------------------------------


@router.get("/sessoes")
async def listar_sessoes(
    ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> list[dict[str, Any]]:
    """Contas abertas, conta pedida primeiro; depois as mais antigas."""
    linhas = (
        await db.execute(
            select(Sessao, PontoAtendimento)
            .join(
                PontoAtendimento,
                and_(
                    PontoAtendimento.loja_id == Sessao.loja_id,
                    PontoAtendimento.id == Sessao.ponto_id,
                ),
            )
            .where(Sessao.loja_id == ator.loja_id, Sessao.status.in_(STATUS_SESSAO_ATIVA))
            .order_by((Sessao.status == "conta_solicitada").desc(), Sessao.aberta_em)
        )
    ).all()
    return [
        {
            "id": str(s.id),
            "status": s.status,
            "ponto": {"id": str(p.id), "tipo": p.tipo, "identificador": p.identificador},
            "nome_cliente": s.nome_cliente,
            "pessoas": s.pessoas,
            "aberta_em": s.aberta_em.isoformat(),
            "total": str(s.total),
            "total_pago": str(s.total_pago),
            "pendente": str(svc.pendente(s)),
            "parada": s.alerta_inatividade_em is not None,
        }
        for s, p in linhas
    ]


async def _conta(db: AsyncSession, sessao: Sessao) -> dict[str, Any]:
    ponto = await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.loja_id == sessao.loja_id, PontoAtendimento.id == sessao.ponto_id
        )
    )
    pagamentos = list(
        await db.scalars(
            select(Pagamento)
            .where(Pagamento.loja_id == sessao.loja_id, Pagamento.sessao_id == sessao.id)
            .order_by(Pagamento.criado_em)
        )
    )
    nomes = await _nomes(db, {p.registrado_por for p in pagamentos} | {sessao.fechada_por})
    loja = await db.scalar(select(Loja).where(Loja.id == sessao.loja_id))
    corpo = (await sessao_saida(db, sessao)).model_dump(mode="json")
    corpo.update(
        pix_modo=pix.config_pix(loja)["modo"] if pix.pix_ativo(loja) else None,
        fidelidade_ativa=fidelidade.ativa(loja),
        pessoas=sessao.pessoas,
        nota_interna=sessao.nota_interna,
        aberta_em=sessao.aberta_em.isoformat(),
        fechada_em=sessao.fechada_em.isoformat() if sessao.fechada_em else None,
        fechada_por=nomes.get(sessao.fechada_por),
        pendente=str(svc.pendente(sessao)),
        nfce_ativa=nfce.ativo(loja),
        tef_modo=tef.config_tef(loja)["modo"],
        tef_parcelas_max=tef.config_tef(loja)["parcelas_max"],
        nfce=nfce.nota_saida(await nfce.nota_da_sessao(db, sessao.loja_id, sessao.id)),
        ponto={"id": str(ponto.id), "tipo": ponto.tipo, "identificador": ponto.identificador},
        pagamentos=[
            {
                "id": str(p.id),
                "metodo": p.metodo,
                "metodo_nome": svc.NOME_METODO[p.metodo],
                "valor": str(p.valor),
                "recebido": str(p.recebido) if p.recebido is not None else None,
                "troco": str(p.troco),
                "status": p.status,
                "descricao": p.descricao,
                "registrado_por": nomes.get(p.registrado_por),
                "pago_em": p.pago_em.isoformat() if p.pago_em else None,
                "motivo_estorno": p.motivo_estorno,
                "pix": pix.pix_saida(p, get_settings().is_dev) if p.txid else None,
            }
            for p in pagamentos
        ],
    )
    return corpo


@router.get("/sessoes/{sessao_id}")
async def detalhar_sessao(
    sessao_id: uuid.UUID, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    return await _conta(db, await obter_sessao(db, ator.loja_id, sessao_id))


class Taxa(BaseModel):
    cobrar_taxa: bool


@router.put("/sessoes/{sessao_id}/taxa")
async def definir_taxa(
    sessao_id: uuid.UUID,
    entrada: Taxa,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    sessao = await svc.definir_taxa(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        cobrar=entrada.cobrar_taxa,
        usuario_id=ator.usuario_id,
    )
    return await _conta(db, sessao)


class Couvert(BaseModel):
    cobrar_couvert: bool


@router.put("/sessoes/{sessao_id}/couvert")
async def definir_couvert(
    sessao_id: uuid.UUID,
    entrada: Couvert,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Tira (ou volta) o couvert artístico desta conta."""
    sessao = await svc.definir_couvert(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        cobrar=entrada.cobrar_couvert,
        usuario_id=ator.usuario_id,
    )
    return await _conta(db, sessao)


class Desconto(BaseModel):
    valor: Dinheiro
    motivo: str | None = Field(default=None, max_length=200)


@router.put("/sessoes/{sessao_id}/desconto")
async def aplicar_desconto(
    sessao_id: uuid.UUID,
    entrada: Desconto,
    ator: Principal = Depends(gerente),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Desconto em reais (só gerente ou dono). Valor 0 remove o desconto."""
    sessao = await svc.aplicar_desconto(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        valor=entrada.valor,
        motivo=(entrada.motivo or "").strip() or None,
        usuario_id=ator.usuario_id,
        limitado=ator.perfil != "dono",
    )
    return await _conta(db, sessao)


class CupomEntrada(BaseModel):
    codigo: str = Field(min_length=2, max_length=30)


@router.post("/sessoes/{sessao_id}/cupom")
async def aplicar_cupom(
    sessao_id: uuid.UUID,
    entrada: CupomEntrada,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    sessao = await promocoes.aplicar_cupom_na_conta(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        codigo=entrada.codigo,
        usuario_id=ator.usuario_id,
    )
    return await _conta(db, sessao)


@router.delete("/sessoes/{sessao_id}/cupom")
async def remover_cupom(
    sessao_id: uuid.UUID, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    sessao = await promocoes.aplicar_cupom_na_conta(
        db, loja=await _loja(db, ator), sessao_id=sessao_id, codigo=None, usuario_id=ator.usuario_id
    )
    return await _conta(db, sessao)


class ClienteEntrada(BaseModel):
    telefone: str = Field(min_length=10, max_length=20)
    nome: str | None = Field(default=None, max_length=60)


class CashbackEntrada(BaseModel):
    valor: Dinheiro | None = Field(default=None, gt=Decimal("0"))


@router.post("/sessoes/{sessao_id}/fidelidade")
async def identificar_cliente(
    sessao_id: uuid.UUID,
    entrada: ClienteEntrada,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Liga a conta ao cliente do programa de fidelidade pelo celular."""
    sessao = await svc.identificar_cliente(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        telefone=entrada.telefone,
        nome=entrada.nome,
        usuario_id=ator.usuario_id,
    )
    return await _conta(db, sessao)


@router.post("/sessoes/{sessao_id}/cashback")
async def usar_cashback(
    sessao_id: uuid.UUID,
    entrada: CashbackEntrada,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Usa o cashback do cliente na conta. Sem valor: o máximo possível."""
    sessao = await svc.usar_cashback(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        valor=entrada.valor,
        usuario_id=ator.usuario_id,
    )
    return await _conta(db, sessao)


@router.delete("/sessoes/{sessao_id}/cashback")
async def desfazer_cashback(
    sessao_id: uuid.UUID, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    sessao = await svc.desfazer_cashback(
        db, loja=await _loja(db, ator), sessao_id=sessao_id, usuario_id=ator.usuario_id
    )
    return await _conta(db, sessao)


@router.get("/sessoes/{sessao_id}/divisao")
async def dividir_por_pessoas(
    sessao_id: uuid.UUID,
    pessoas: int = Query(ge=1, le=50),
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Parte de cada pessoa sobre o que falta pagar."""
    sessao = await obter_sessao(db, ator.loja_id, sessao_id)
    falta = svc.pendente(sessao)
    partes = svc.dividir_igual(falta, pessoas)
    return {
        "pendente": str(falta),
        "partes": [
            {"valor": str(v), "descricao": f"Parte {i + 1} de {pessoas}"}
            for i, v in enumerate(partes)
        ],
    }


class DivisaoItens(BaseModel):
    itens: list[uuid.UUID] = Field(min_length=1, max_length=100)


@router.post("/sessoes/{sessao_id}/divisao/itens")
async def dividir_por_itens(
    sessao_id: uuid.UUID,
    entrada: DivisaoItens,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Valor dos itens escolhidos (com a taxa proporcional), para virar um pagamento."""
    sessao = await obter_sessao(db, ator.loja_id, sessao_id)
    return await svc.valor_dos_itens(
        db, loja=await _loja(db, ator), sessao=sessao, itens_ids=entrada.itens
    )


class NovoPagamento(BaseModel):
    metodo: Literal["pix_balcao", "dinheiro", "credito", "debito", "voucher", "outro"]
    valor: Dinheiro
    recebido: Dinheiro | None = None
    descricao: str | None = Field(default=None, max_length=200)


@router.post("/sessoes/{sessao_id}/pagamentos", status_code=201)
async def registrar_pagamento(
    sessao_id: uuid.UUID,
    entrada: NovoPagamento,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    pag = await svc.registrar_pagamento(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        metodo=entrada.metodo,
        valor=entrada.valor,
        recebido=entrada.recebido,
        descricao=(entrada.descricao or "").strip() or None,
        usuario_id=ator.usuario_id,
    )
    conta = await _conta(db, await obter_sessao(db, ator.loja_id, sessao_id))
    return {"pagamento_id": str(pag.id), "troco": str(pag.troco), "conta": conta}


# --- Pix com QR na tela ------------------------------------------------------------


class NovoPix(BaseModel):
    valor: Dinheiro
    descricao: str | None = Field(default=None, max_length=200)


@router.post("/sessoes/{sessao_id}/pagamentos/pix", status_code=201)
async def gerar_pix(
    sessao_id: uuid.UUID,
    entrada: NovoPix,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """QR Pix na tela do caixa. Com PSP, confirma sozinho; com Pix estático,
    o caixa confere no extrato e confirma à mão."""
    loja = await _loja(db, ator)
    turno = await svc.exigir_turno(db, loja.id, ator.usuario_id)
    sessao = await obter_sessao(db, ator.loja_id, sessao_id)
    svc.exigir_ativa(sessao)
    pag = await pix.criar_pix(
        db,
        loja=loja,
        sessao=sessao,
        valor=entrada.valor,
        metodo="pix_balcao",
        turno_id=turno.id,
        usuario_id=ator.usuario_id,
        descricao=(entrada.descricao or "").strip() or None,
    )
    return {
        "pagamento": pix.pix_saida(pag, get_settings().is_dev),
        "conta": await _conta_de(db, ator, pag),
    }


async def _conta_de(db: AsyncSession, ator: Principal, pag: Pagamento) -> dict[str, Any]:
    return await _conta(db, await obter_sessao(db, ator.loja_id, pag.sessao_id))


async def _pix(db: AsyncSession, ator: Principal, pagamento_id: uuid.UUID) -> Pagamento:
    pag = await db.scalar(
        select(Pagamento).where(Pagamento.loja_id == ator.loja_id, Pagamento.id == pagamento_id)
    )
    if pag is None or pag.txid is None:
        raise ErroApi("nao_encontrado", "Pix não encontrado.", 404)
    return pag


@router.post("/pagamentos/{pagamento_id}/confirmar")
async def confirmar_pix(
    pagamento_id: uuid.UUID,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Pix estático: o caixa viu o dinheiro no extrato. Cobrança no PSP não se
    confirma à mão: só pelo webhook ou pela consulta ao PSP."""
    pag = await _pix(db, ator, pagamento_id)
    if pag.psp != "estatico":
        raise ErroApi(
            "confirmacao_pelo_psp",
            'Este Pix é confirmado pelo banco. Use "Consultar" se demorar.',
            409,
        )
    if pag.status not in ("pendente", "expirado"):
        raise ErroApi("pix_nao_pendente", "Este Pix não está aguardando pagamento.", 409)
    await pix.confirmar(db, loja=await _loja(db, ator), pag=pag, usuario_id=ator.usuario_id)
    return await _conta_de(db, ator, pag)


@router.post("/pagamentos/{pagamento_id}/consultar")
async def consultar_pix(
    pagamento_id: uuid.UUID,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    pag = await _pix(db, ator, pagamento_id)
    await pix.processar_txid(db, await _loja(db, ator), pag.txid)
    return await _conta_de(db, ator, pag)


@router.post("/pagamentos/{pagamento_id}/cancelar")
async def cancelar_pix(
    pagamento_id: uuid.UUID,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    pag = await _pix(db, ator, pagamento_id)
    await pix.cancelar_pix(db, loja=await _loja(db, ator), pag=pag, usuario_id=ator.usuario_id)
    return await _conta_de(db, ator, pag)


@router.post("/pagamentos/{pagamento_id}/simular")
async def simular_pix(
    pagamento_id: uuid.UUID,
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Só em APP_ENV=dev, PSP de teste: simula o cliente pagando."""
    if not get_settings().is_dev:
        raise ErroApi("nao_encontrado", "Rota não encontrada.", 404)
    pag = await _pix(db, ator, pagamento_id)
    if pag.psp != "fake":
        raise ErroApi("nao_simulavel", "Só o PSP de teste simula pagamento.", 409)
    try:
        await FakePixProvider({}).simular_pagamento(pag.txid)
    except ErroPsp as e:
        raise ErroApi("nao_simulavel", str(e), 409) from None
    await pix.processar_txid(db, await _loja(db, ator), pag.txid)
    return await _conta_de(db, ator, pag)


class Estorno(BaseModel):
    motivo: str = Field(max_length=200)

    _motivo = field_validator("motivo")(_texto())


@router.post("/pagamentos/{pagamento_id}/estornar")
async def estornar(
    pagamento_id: uuid.UUID,
    entrada: Estorno,
    ator: Principal = Depends(gerente),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    pag = await svc.estornar_pagamento(
        db,
        loja=await _loja(db, ator),
        pagamento_id=pagamento_id,
        motivo=entrada.motivo,
        usuario_id=ator.usuario_id,
    )
    return await _conta(db, await obter_sessao(db, ator.loja_id, pag.sessao_id))


@router.post("/sessoes/{sessao_id}/fechar")
async def fechar_sessao(
    sessao_id: uuid.UUID, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    sessao = await svc.fechar_sessao(
        db, loja=await _loja(db, ator), sessao_id=sessao_id, usuario_id=ator.usuario_id
    )
    return await _conta(db, sessao)


@router.post("/sessoes/{sessao_id}/reabrir")
async def reabrir_sessao(
    sessao_id: uuid.UUID,
    entrada: Estorno,
    ator: Principal = Depends(gerente),
    db: AsyncSession = Depends(db_loja),
) -> dict[str, Any]:
    """Conta fechada por engano (gerente, com motivo)."""
    sessao = await svc.reabrir_sessao(
        db,
        loja=await _loja(db, ator),
        sessao_id=sessao_id,
        motivo=entrada.motivo,
        usuario_id=ator.usuario_id,
    )
    return await _conta(db, sessao)


@router.post("/sessoes/{sessao_id}/nfce")
async def emitir_nfce(
    sessao_id: uuid.UUID, ator: Principal = Depends(operador), db: AsyncSession = Depends(db_loja)
) -> dict[str, Any]:
    """Emite a NFC-e agora (conta fechada). Se já há nota pendente, tenta de novo."""
    loja = await _loja(db, ator)
    if not nfce.ativo(loja):
        raise ErroApi("nfce_desligada", "A emissão de NFC-e não está ligada.", 409)
    sessao = await obter_sessao(db, ator.loja_id, sessao_id)
    if sessao.status != "fechada":
        raise ErroApi("conta_aberta", "Feche a conta antes de emitir a nota.", 409)
    doc = await nfce.enfileirar(db, loja, sessao, forcar=True)
    if doc is None:
        raise ErroApi("sem_valor", "Conta sem valor não gera nota.", 422)
    if doc.status == "pendente":
        await nfce.emitir(db, loja, doc)
    await db.commit()
    return await _conta(db, sessao)


@router.get("/fechadas")
async def contas_fechadas(
    ator: Principal = Depends(operador),
    db: AsyncSession = Depends(db_loja),
    limite: int = Query(default=30, ge=1, le=100),
) -> list[dict[str, Any]]:
    """Últimas contas fechadas (para reimprimir a conferência)."""
    linhas = (
        await db.execute(
            select(Sessao, PontoAtendimento.identificador)
            .join(
                PontoAtendimento,
                and_(
                    PontoAtendimento.loja_id == Sessao.loja_id,
                    PontoAtendimento.id == Sessao.ponto_id,
                ),
            )
            .where(Sessao.loja_id == ator.loja_id, Sessao.status == "fechada")
            .order_by(func.coalesce(Sessao.fechada_em, Sessao.aberta_em).desc())
            .limit(limite)
        )
    ).all()
    return [
        {
            "id": str(s.id),
            "identificador": ident,
            "nome_cliente": s.nome_cliente,
            "total": str(s.total),
            "fechada_em": s.fechada_em.isoformat() if s.fechada_em else None,
        }
        for s, ident in linhas
    ]
