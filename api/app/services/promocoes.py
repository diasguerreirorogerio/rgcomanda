"""Promoções (preço por horário, como happy hour) e cupons de desconto.

Promoção: muda o preço do produto (ou de uma categoria inteira) enquanto
vale: entre `valida_de` e `valida_ate` e dentro do `horario` (mesmo formato
do horário de categoria, no fuso da loja). Percentual ou preço fixo; se
duas valem para o mesmo produto, fica o menor preço. Os adicionais não
entram no desconto. O pedido guarda o preço original e o nome da promoção.

Cupom: desconto na conta inteira (percentual ou valor), com pedido mínimo,
validade e limite de usos. Fica ligado à conta; o desconto acompanha o
subtotal (`recalcular_sessao`) e o uso conta quando a conta fecha.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Cupom, Loja, Promocao, Sessao
from app.schemas.comum import arredondar

ZERO = Decimal("0.00")


def promocao_dict(p: Promocao) -> dict[str, Any]:
    """Forma serializável (vai no cache do cardápio)."""
    return {
        "id": str(p.id),
        "nome": p.nome,
        "tipo": p.tipo,
        "valor": str(p.valor),
        "produtos": [str(x) for x in (p.produtos or [])],
        "categorias": [str(x) for x in (p.categorias or [])],
        "horario": p.horario or None,
        "valida_de": p.valida_de.isoformat() if p.valida_de else None,
        "valida_ate": p.valida_ate.isoformat() if p.valida_ate else None,
    }


async def promocoes_ativas(db: AsyncSession, loja_id: uuid.UUID) -> list[dict[str, Any]]:
    return [
        promocao_dict(p)
        for p in await db.scalars(
            select(Promocao)
            .where(Promocao.loja_id == loja_id, Promocao.ativo.is_(True))
            .order_by(Promocao.criado_em)
        )
    ]


def vigente(promo: dict[str, Any], agora_utc: datetime, fuso: str) -> bool:
    if promo.get("valida_de") and agora_utc < datetime.fromisoformat(promo["valida_de"]):
        return False
    if promo.get("valida_ate") and agora_utc >= datetime.fromisoformat(promo["valida_ate"]):
        return False
    from app.services.cardapio import dentro_do_horario

    return dentro_do_horario(promo.get("horario"), agora_utc.astimezone(ZoneInfo(fuso)))


def preco_com_promocao(
    promos: list[dict[str, Any]],
    produto_id: str,
    categoria_id: str,
    preco: Decimal,
    agora_utc: datetime,
    fuso: str,
) -> tuple[Decimal, str | None]:
    """(preço a cobrar, nome da promoção ou None)."""
    melhor, nome = preco, None
    for p in promos:
        if produto_id not in p["produtos"] and categoria_id not in p["categorias"]:
            continue
        if not vigente(p, agora_utc, fuso):
            continue
        valor = Decimal(p["valor"])
        if p["tipo"] == "percentual":
            novo = arredondar(preco * (Decimal("100") - valor) / Decimal("100"))
        else:
            novo = arredondar(valor)
        if novo < melhor:
            melhor, nome = max(novo, ZERO), p["nome"]
    return melhor, nome


def aplicar_no_cardapio(estrutura: dict[str, Any], agora_utc: datetime) -> dict[str, Any]:
    """Acrescenta `preco_promocional` e `promocao` nos produtos em promoção agora."""
    promos = estrutura.get("promocoes") or []
    if not promos:
        return estrutura
    fuso = estrutura["loja"]["fuso"]
    categorias = []
    for c in estrutura["categorias"]:
        produtos = []
        for p in c["produtos"]:
            preco, nome = preco_com_promocao(
                promos, p["id"], c["id"], Decimal(p["preco"]), agora_utc, fuso
            )
            if nome is not None:
                p = {**p, "preco_promocional": str(preco), "promocao": nome}
            produtos.append(p)
        categorias.append({**c, "produtos": produtos})
    return {**estrutura, "categorias": categorias}


# --- Cupons ---------------------------------------------------------------------------


def normalizar_codigo(codigo: str) -> str:
    return "".join(codigo.split()).upper()


def desconto_do_cupom(cupom: Cupom, subtotal: Decimal) -> Decimal:
    if subtotal <= 0 or subtotal < cupom.pedido_minimo:
        return ZERO
    if cupom.tipo == "percentual":
        return arredondar(subtotal * cupom.valor / Decimal("100"))
    return min(arredondar(cupom.valor), subtotal)


async def _dono_do_cupom_confere(db: AsyncSession, cupom: Cupom, sessao: Sessao | None) -> bool:
    """Cupom pessoal: vale para o cliente da fidelidade ligado à conta ou, num
    pedido online, para o mesmo celular informado na entrega (liga a conta a ele)."""
    if cupom.cliente_fidelidade_id is None:
        return True
    if sessao is None:
        return False
    if sessao.cliente_fidelidade_id == cupom.cliente_fidelidade_id:
        return True
    if sessao.cliente_fidelidade_id is not None:
        return False
    from app.models import ClienteFidelidade
    from app.services.fidelidade import normalizar_telefone

    telefone = ((sessao.entrega or {}).get("telefone")) or ""
    if not telefone:
        return False
    try:
        tel = normalizar_telefone(telefone)
    except ErroApi:
        return False
    dono = await db.scalar(
        select(ClienteFidelidade.telefone).where(
            ClienteFidelidade.loja_id == cupom.loja_id,
            ClienteFidelidade.id == cupom.cliente_fidelidade_id,
        )
    )
    if dono != tel:
        return False
    sessao.cliente_fidelidade_id = cupom.cliente_fidelidade_id
    return True


async def cupom_valido(
    db: AsyncSession,
    loja: Loja,
    codigo: str,
    subtotal: Decimal,
    sessao: Sessao | None = None,
) -> Cupom:
    cupom = await db.scalar(
        select(Cupom).where(
            Cupom.loja_id == loja.id,
            func.upper(Cupom.codigo) == normalizar_codigo(codigo),
        )
    )
    agora = datetime.now(UTC)
    if cupom is None or not cupom.ativo:
        raise ErroApi("cupom_invalido", "Cupom não encontrado.", 422)
    if cupom.valido_ate and agora >= cupom.valido_ate:
        raise ErroApi("cupom_vencido", "Este cupom venceu.", 422)
    if cupom.limite_usos is not None and cupom.usos >= cupom.limite_usos:
        raise ErroApi("cupom_esgotado", "Este cupom já foi todo usado.", 422)
    if not await _dono_do_cupom_confere(db, cupom, sessao):
        raise ErroApi(
            "cupom_pessoal",
            "Este cupom é pessoal. Informe o celular da fidelidade de quem ganhou o cupom.",
            422,
        )
    if subtotal < cupom.pedido_minimo:
        minimo = f"R$ {cupom.pedido_minimo:.2f}".replace(".", ",")
        raise ErroApi(
            "cupom_pedido_minimo",
            f"Este cupom vale para contas a partir de {minimo}.",
            422,
            {"pedido_minimo": str(cupom.pedido_minimo)},
        )
    return cupom


def vincular(sessao: Sessao, cupom: Cupom) -> None:
    sessao.cupom_id = cupom.id
    sessao.cupom_codigo = cupom.codigo


def desvincular(sessao: Sessao) -> None:
    sessao.cupom_id = None
    sessao.cupom_codigo = None
    sessao.cupom_desconto = ZERO


async def calcular_desconto(db: AsyncSession, sessao: Sessao, subtotal: Decimal) -> Decimal:
    if sessao.cupom_id is None:
        return ZERO
    cupom = await db.scalar(
        select(Cupom).where(Cupom.loja_id == sessao.loja_id, Cupom.id == sessao.cupom_id)
    )
    if cupom is None:
        return ZERO
    if cupom.cliente_fidelidade_id and cupom.cliente_fidelidade_id != sessao.cliente_fidelidade_id:
        return ZERO  # cupom pessoal de outro cliente (ex.: trocaram o celular da conta)
    return desconto_do_cupom(cupom, subtotal)


async def contar_uso(db: AsyncSession, sessao: Sessao) -> None:
    """Na hora de fechar a conta."""
    if sessao.cupom_id is None or sessao.cupom_desconto <= 0:
        return
    await db.execute(
        update(Cupom)
        .where(Cupom.loja_id == sessao.loja_id, Cupom.id == sessao.cupom_id)
        .values(usos=Cupom.usos + 1)
        .execution_options(synchronize_session=False)
    )


async def desfazer_uso(db: AsyncSession, sessao: Sessao) -> None:
    """Conta reaberta: o cupom volta a contar só quando ela fechar de novo."""
    if sessao.cupom_id is None or sessao.cupom_desconto <= 0:
        return
    await db.execute(
        update(Cupom)
        .where(Cupom.loja_id == sessao.loja_id, Cupom.id == sessao.cupom_id, Cupom.usos > 0)
        .values(usos=Cupom.usos - 1)
        .execution_options(synchronize_session=False)
    )


async def aplicar_cupom_na_conta(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao_id: uuid.UUID,
    codigo: str | None,
    usuario_id: uuid.UUID | None,
) -> Sessao:
    """Liga (ou, com `codigo` vazio, tira) o cupom da conta aberta."""
    from app.services.atendimento import avisar_sessao, exigir_ativa
    from app.services.caixa import _recalcular, _travar_sessao
    from app.services.eventos import registrar

    sessao = await _travar_sessao(db, loja.id, sessao_id)
    exigir_ativa(sessao)
    await _recalcular(db, loja, sessao)
    if codigo:
        cupom = await cupom_valido(db, loja, codigo, sessao.subtotal, sessao)
        vincular(sessao, cupom)
    else:
        desvincular(sessao)
    await _recalcular(db, loja, sessao)
    if sessao.total_pago > sessao.total:
        raise ErroApi(
            "pago_maior_que_total",
            "Já foi pago mais do que o novo total. Estorne um pagamento antes.",
            409,
        )
    registrar(
        db,
        loja.id,
        "sessao.cupom",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={"cupom": sessao.cupom_codigo, "desconto": str(sessao.cupom_desconto)},
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    return sessao
