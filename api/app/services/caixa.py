"""Caixa (regra 6.3): turno, sangria/suprimento, pagamentos mistos e parciais,
divisão de conta, taxa de serviço, desconto e fechamento da sessão.

Todo pagamento registrado no balcão pertence ao turno aberto. O total pago da
sessão é sempre a soma dos pagamentos `pago` (recalculada, nunca incrementada).
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import (
    CaixaTurno,
    Chamado,
    Loja,
    MovimentoCaixa,
    Pagamento,
    Pedido,
    PedidoItem,
    PontoAtendimento,
    Sessao,
)
from app.models.atendimento import STATUS_SESSAO_ATIVA
from app.schemas.comum import arredondar
from app.services.atendimento import avisar_sessao, exigir_ativa
from app.services.eventos import publicar, registrar
from app.services.pagamento.base import ErroPsp
from app.services.sessao import config_da_loja, recalcular_sessao, sessao_ativa_do_ponto

ZERO = Decimal("0.00")
# Métodos registrados no balcão (Pix online do cliente entra na Fase 8).
METODOS_BALCAO = ("pix_balcao", "dinheiro", "credito", "debito", "voucher", "outro")
NOME_METODO = {
    "pix_online": "Pix (cliente)",
    "pix_balcao": "Pix no balcão",
    "cartao_online": "Cartão (cliente)",
    "dinheiro": "Dinheiro",
    "credito": "Crédito",
    "debito": "Débito",
    "voucher": "Voucher",
    "outro": "Outro",
    "ifood": "iFood (pago no app)",
    "vale_presente": "Vale-presente",
    "fiado": "Fiado (a receber)",
    "app_delivery": "App de delivery (pago no app)",
}


def pendente(sessao: Sessao) -> Decimal:
    return max(ZERO, sessao.total - sessao.total_pago)


# --- Turno -----------------------------------------------------------------------------


async def turno_aberto(
    db: AsyncSession, loja_id: uuid.UUID, usuario_id: uuid.UUID
) -> CaixaTurno | None:
    """O turno aberto do operador. Cada operador tem a própria gaveta."""
    return await db.scalar(
        select(CaixaTurno).where(
            CaixaTurno.loja_id == loja_id,
            CaixaTurno.aberto_por == usuario_id,
            CaixaTurno.status == "aberto",
        )
    )


async def turnos_abertos(db: AsyncSession, loja_id: uuid.UUID) -> list[CaixaTurno]:
    return list(
        await db.scalars(
            select(CaixaTurno)
            .where(CaixaTurno.loja_id == loja_id, CaixaTurno.status == "aberto")
            .order_by(CaixaTurno.aberto_em)
        )
    )


async def exigir_turno(db: AsyncSession, loja_id: uuid.UUID, usuario_id: uuid.UUID) -> CaixaTurno:
    turno = await turno_aberto(db, loja_id, usuario_id)
    if turno is None:
        raise ErroApi("turno_fechado", "Abra o seu caixa antes de registrar valores.", 409)
    return turno


async def abrir_turno(
    db: AsyncSession, *, loja_id: uuid.UUID, valor_abertura: Decimal, usuario_id: uuid.UUID
) -> CaixaTurno:
    if await turno_aberto(db, loja_id, usuario_id) is not None:
        raise ErroApi("turno_ja_aberto", "Você já tem um caixa aberto.", 409)
    turno = CaixaTurno(
        loja_id=loja_id, valor_abertura=valor_abertura, aberto_por=usuario_id, status="aberto"
    )
    db.add(turno)
    try:
        await db.flush()
    except IntegrityError:
        # Duplo clique abrindo o caixa: o índice único parcial barra o segundo.
        await db.rollback()
        raise ErroApi("turno_ja_aberto", "Você já tem um caixa aberto.", 409) from None
    registrar(
        db,
        loja_id,
        "turno.aberto",
        ref_tabela="caixa_turno",
        ref_id=turno.id,
        usuario_id=usuario_id,
        dados={"valor_abertura": str(valor_abertura)},
    )
    await db.commit()
    await publicar(loja_id, "turno.atualizado", turno_id=turno.id)
    return turno


def sangria_sugerida(loja: Loja, turno: CaixaTurno, esperado: Decimal) -> Decimal | None:
    """Quanto tirar da gaveta quando ela passa do limite da loja: o que excede o
    fundo de troco. Sem limite, ou abaixo dele, não sugere nada."""
    limite = Decimal(str(config_da_loja(loja).get("limite_gaveta") or "0"))
    if limite <= 0 or esperado <= limite:
        return None
    sobra = esperado - turno.valor_abertura
    return arredondar(sobra) if sobra > 0 else None


async def movimentar(
    db: AsyncSession,
    *,
    loja_id: uuid.UUID,
    tipo: str,
    valor: Decimal,
    motivo: str,
    usuario_id: uuid.UUID,
) -> MovimentoCaixa:
    turno = await exigir_turno(db, loja_id, usuario_id)
    if tipo == "sangria":
        resumo = await resumo_turno(db, turno)
        if valor > Decimal(resumo["dinheiro_esperado"]):
            raise ErroApi(
                "sangria_maior_que_saldo",
                "A sangria é maior que o dinheiro esperado na gaveta.",
                409,
                {"dinheiro_esperado": resumo["dinheiro_esperado"]},
            )
    mov = MovimentoCaixa(
        loja_id=loja_id,
        turno_id=turno.id,
        tipo=tipo,
        valor=valor,
        motivo=motivo,
        usuario_id=usuario_id,
    )
    db.add(mov)
    await db.flush()
    registrar(
        db,
        loja_id,
        f"caixa.{tipo}",
        ref_tabela="movimento_caixa",
        ref_id=mov.id,
        usuario_id=usuario_id,
        dados={"valor": str(valor), "motivo": motivo},
    )
    await db.commit()
    await publicar(loja_id, "turno.atualizado", turno_id=turno.id)
    return mov


async def resumo_turno(db: AsyncSession, turno: CaixaTurno) -> dict:
    """Totais do turno por método (pagamentos `pago`), troco dado, sangrias,
    suprimentos e o dinheiro que deveria estar na gaveta."""
    por_metodo: dict[str, dict[str, str | int]] = {}
    for metodo, total, qtd in await db.execute(
        select(Pagamento.metodo, func.sum(Pagamento.valor), func.count())
        .where(
            Pagamento.loja_id == turno.loja_id,
            Pagamento.turno_id == turno.id,
            Pagamento.status == "pago",
        )
        .group_by(Pagamento.metodo)
    ):
        por_metodo[metodo] = {
            "metodo": metodo,
            "nome": NOME_METODO[metodo],
            "total": str(arredondar(Decimal(total))),
            "quantidade": qtd,
        }
    movs = dict(
        (
            await db.execute(
                select(MovimentoCaixa.tipo, func.coalesce(func.sum(MovimentoCaixa.valor), 0))
                .where(
                    MovimentoCaixa.loja_id == turno.loja_id,
                    MovimentoCaixa.turno_id == turno.id,
                )
                .group_by(MovimentoCaixa.tipo)
            )
        ).all()
    )
    estornados = await db.scalar(
        select(func.count()).where(
            Pagamento.loja_id == turno.loja_id,
            Pagamento.turno_id == turno.id,
            Pagamento.status == "estornado",
        )
    )
    dinheiro = Decimal(str(por_metodo.get("dinheiro", {}).get("total", "0")))
    sangrias = arredondar(Decimal(movs.get("sangria", 0)))
    suprimentos = arredondar(Decimal(movs.get("suprimento", 0)))
    devolvido = arredondar(Decimal(movs.get("estorno", 0)))
    # `valor` do pagamento em dinheiro já é o líquido (recebido − troco).
    esperado = arredondar(turno.valor_abertura + dinheiro + suprimentos - sangrias - devolvido)
    # Fiado quita a conta, mas ainda não é dinheiro recebido.
    total = sum(
        (Decimal(str(m["total"])) for m in por_metodo.values() if m["metodo"] != "fiado"), ZERO
    )
    from app.services.fiado import recebido_no_turno

    return {
        "valor_abertura": str(turno.valor_abertura),
        "por_metodo": sorted(por_metodo.values(), key=lambda m: str(m["metodo"])),
        "total_recebido": str(arredondar(total)),
        "sangrias": str(sangrias),
        "suprimentos": str(suprimentos),
        "estornos_dinheiro": str(devolvido),
        "dinheiro_esperado": str(esperado),
        "estornados": estornados or 0,
        "fiado_recebido": await recebido_no_turno(db, turno),
    }


# Notas e moedas em circulação.
CEDULAS = tuple(Decimal(v) for v in "200 100 50 20 10 5 2 1 0.50 0.25 0.10 0.05 0.01".split())


async def fechar_turno(
    db: AsyncSession,
    *,
    loja_id: uuid.UUID,
    turno_id: uuid.UUID,
    valor_contado: Decimal,
    usuario_id: uuid.UUID,
    fecha_de_outros: bool = False,
    cedulas: dict[Decimal, int] | None = None,
) -> CaixaTurno:
    """Cada operador fecha o próprio caixa; gerente e dono fecham qualquer um
    (ex.: o operador foi embora sem fechar)."""
    turno = await db.scalar(
        select(CaixaTurno)
        .where(CaixaTurno.loja_id == loja_id, CaixaTurno.id == turno_id)
        .with_for_update()
    )
    if turno is None:
        raise ErroApi("nao_encontrado", "Turno não encontrado.", 404)
    if turno.status != "aberto":
        raise ErroApi("turno_ja_fechado", "Este turno já foi fechado.", 409)
    if turno.aberto_por != usuario_id and not fecha_de_outros:
        raise ErroApi(
            "turno_de_outro_operador",
            "Este caixa é de outro operador. Só ele, o gerente ou o dono podem fechá-lo.",
            403,
        )
    if cedulas:
        if invalidas := set(cedulas) - set(CEDULAS):
            raise ErroApi("cedula_invalida", f"Não existe nota ou moeda de {min(invalidas)}.", 422)
        if sum((v * n for v, n in cedulas.items()), ZERO) != valor_contado:
            raise ErroApi(
                "contagem_nao_bate", "A soma das notas e moedas não é o valor contado.", 422
            )
    resumo = await resumo_turno(db, turno)
    esperado = Decimal(resumo["dinheiro_esperado"])
    turno.status = "fechado"
    turno.fechado_em = datetime.now(UTC)
    turno.fechado_por = usuario_id
    turno.valor_contado = valor_contado
    turno.diferenca = arredondar(valor_contado - esperado)
    if cedulas:
        resumo["cedulas"] = [
            {"valor": str(arredondar(v)), "quantidade": n}
            for v, n in sorted(cedulas.items(), reverse=True)
            if n
        ]
    turno.resumo = resumo
    registrar(
        db,
        loja_id,
        "turno.fechado",
        ref_tabela="caixa_turno",
        ref_id=turno.id,
        usuario_id=usuario_id,
        dados={
            "valor_contado": str(valor_contado),
            "dinheiro_esperado": str(esperado),
            "diferenca": str(turno.diferenca),
        },
    )
    await db.commit()
    await publicar(loja_id, "turno.atualizado", turno_id=turno.id)
    return turno


# --- Conta ------------------------------------------------------------------------------


async def recalcular_pago(db: AsyncSession, sessao: Sessao) -> None:
    pago = await db.scalar(
        select(func.coalesce(func.sum(Pagamento.valor), 0)).where(
            Pagamento.loja_id == sessao.loja_id,
            Pagamento.sessao_id == sessao.id,
            Pagamento.status == "pago",
        )
    )
    sessao.total_pago = arredondar(Decimal(pago))


async def _tipo_ponto(db: AsyncSession, sessao: Sessao) -> str:
    from app.models import PontoAtendimento

    return await db.scalar(
        select(PontoAtendimento.tipo).where(
            PontoAtendimento.loja_id == sessao.loja_id, PontoAtendimento.id == sessao.ponto_id
        )
    )


async def _recalcular(db: AsyncSession, loja: Loja, sessao: Sessao) -> None:
    await recalcular_sessao(db, sessao, loja, await _tipo_ponto(db, sessao))
    await recalcular_pago(db, sessao)


async def _travar_sessao(db: AsyncSession, loja_id: uuid.UUID, sessao_id: uuid.UUID) -> Sessao:
    sessao = await db.scalar(
        select(Sessao).where(Sessao.loja_id == loja_id, Sessao.id == sessao_id).with_for_update()
    )
    if sessao is None:
        raise ErroApi("nao_encontrado", "Atendimento não encontrado.", 404)
    await db.refresh(sessao)
    return sessao


async def definir_taxa(
    db: AsyncSession, *, loja: Loja, sessao_id: uuid.UUID, cobrar: bool, usuario_id: uuid.UUID
) -> Sessao:
    """O cliente pode recusar a taxa de serviço (e voltar atrás)."""
    sessao = await _travar_sessao(db, loja.id, sessao_id)
    exigir_ativa(sessao)
    sessao.cobrar_taxa = cobrar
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
        "sessao.taxa",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={"cobrar": cobrar, "taxa": str(sessao.taxa_servico)},
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    return sessao


async def definir_couvert(
    db: AsyncSession, *, loja: Loja, sessao_id: uuid.UUID, cobrar: bool, usuario_id: uuid.UUID
) -> Sessao:
    """O caixa pode tirar o couvert artístico da conta (e voltar atrás)."""
    sessao = await _travar_sessao(db, loja.id, sessao_id)
    exigir_ativa(sessao)
    sessao.cobrar_couvert = cobrar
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
        "sessao.couvert",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={"cobrar": cobrar, "couvert": str(sessao.couvert)},
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    return sessao


async def aplicar_desconto(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao_id: uuid.UUID,
    valor: Decimal,
    motivo: str | None,
    usuario_id: uuid.UUID,
    limitado: bool = False,
) -> Sessao:
    """Desconto em reais sobre a conta (só gerente ou dono; a rota verifica).
    `limitado`: vale o teto do gerente. Baixar um desconto é sempre permitido."""
    sessao = await _travar_sessao(db, loja.id, sessao_id)
    exigir_ativa(sessao)
    bruto = (
        sessao.subtotal
        + sessao.rodizio_valor
        + sessao.taxa_servico
        + sessao.taxa_entrega
        + sessao.couvert
        + sessao.consumacao_complemento
    )
    if valor > bruto:
        raise ErroApi(
            "desconto_maior_que_conta",
            "O desconto não pode passar do valor da conta.",
            422,
            {"maximo": str(bruto)},
        )
    anterior = sessao.desconto
    pct = Decimal(str(config_da_loja(loja).get("desconto_max_gerente_pct", "100")))
    teto = arredondar(bruto * pct / 100)
    if limitado and valor > teto and valor > anterior:
        raise ErroApi(
            "desconto_acima_do_limite",
            f"O gerente pode dar até {pct.normalize():f}% de desconto nesta conta "
            f"(R$ {str(teto).replace('.', ',')}). Acima disso, peça ao dono.",
            403,
            {"maximo": str(teto)},
        )
    sessao.desconto = valor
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
        "sessao.desconto",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={"de": str(anterior), "para": str(valor), "motivo": motivo},
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    return sessao


# --- Fidelidade ---------------------------------------------------------------------------


async def identificar_cliente(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao_id: uuid.UUID,
    telefone: str,
    nome: str | None,
    usuario_id: uuid.UUID | None,
) -> Sessao:
    from app.services import fidelidade

    sessao = await _travar_sessao(db, loja.id, sessao_id)
    exigir_ativa(sessao)
    c = await fidelidade.identificar(db, loja, sessao, telefone, nome)
    registrar(
        db,
        loja.id,
        "fidelidade.identificado",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={"cliente_id": str(c.id)},
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    return sessao


async def usar_cashback(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao_id: uuid.UUID,
    valor: Decimal | None,
    usuario_id: uuid.UUID,
) -> Sessao:
    """Usa o saldo do cliente como desconto. Sem valor: o máximo possível."""
    from app.services import fidelidade

    sessao = await _travar_sessao(db, loja.id, sessao_id)
    exigir_ativa(sessao)
    await _recalcular(db, loja, sessao)
    if valor is None:
        resumo = await fidelidade.resumo(db, loja, sessao)
        saldo = Decimal(resumo["saldo"]) if resumo else ZERO
        valor = min(saldo, pendente(sessao))
    await fidelidade.resgatar(db, loja, sessao, valor, usuario_id)
    await _recalcular(db, loja, sessao)
    registrar(
        db,
        loja.id,
        "fidelidade.resgate",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={"valor": str(valor)},
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    return sessao


async def desfazer_cashback(
    db: AsyncSession, *, loja: Loja, sessao_id: uuid.UUID, usuario_id: uuid.UUID
) -> Sessao:
    from app.services import fidelidade

    sessao = await _travar_sessao(db, loja.id, sessao_id)
    exigir_ativa(sessao)
    valor = sessao.cashback_usado
    await fidelidade.desfazer_resgate(db, loja, sessao, usuario_id)
    await _recalcular(db, loja, sessao)
    registrar(
        db,
        loja.id,
        "fidelidade.resgate_desfeito",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={"valor": str(valor)},
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    return sessao


# --- Pagamentos -------------------------------------------------------------------------


async def registrar_pagamento(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao_id: uuid.UUID,
    metodo: str,
    valor: Decimal,
    recebido: Decimal | None,
    descricao: str | None,
    usuario_id: uuid.UUID,
) -> Pagamento:
    """Pagamento parcial ou total no balcão. Cartão e Pix no balcão são só
    registrados (maquininha e app do banco são externos). Dinheiro calcula troco."""
    if metodo not in METODOS_BALCAO:
        raise ErroApi("metodo_invalido", "Forma de pagamento inválida.", 422)
    if valor <= 0:
        raise ErroApi("valor_invalido", "Informe um valor maior que zero.", 422)
    turno = await exigir_turno(db, loja.id, usuario_id)
    sessao = await _travar_sessao(db, loja.id, sessao_id)
    exigir_ativa(sessao)
    await _recalcular(db, loja, sessao)
    falta = pendente(sessao)
    if valor > falta:
        raise ErroApi(
            "valor_maior_que_pendente",
            "O valor passa do que falta pagar.",
            422,
            {"pendente": str(falta)},
        )
    troco = ZERO
    if metodo == "dinheiro":
        recebido = valor if recebido is None else recebido
        if recebido < valor:
            raise ErroApi(
                "recebido_menor_que_valor", "O valor recebido é menor que o valor a pagar.", 422
            )
        troco = arredondar(recebido - valor)
    else:
        recebido = None
    agora = datetime.now(UTC)
    pag = Pagamento(
        loja_id=loja.id,
        sessao_id=sessao.id,
        turno_id=turno.id,
        metodo=metodo,
        valor=valor,
        recebido=recebido,
        troco=troco,
        status="pago",
        pago_em=agora,
        descricao=descricao,
        registrado_por=usuario_id,
    )
    db.add(pag)
    await db.flush()
    await recalcular_pago(db, sessao)
    sessao.ultimo_movimento_em = agora
    registrar(
        db,
        loja.id,
        "pagamento.registrado",
        ref_tabela="pagamento",
        ref_id=pag.id,
        usuario_id=usuario_id,
        dados={
            "sessao_id": str(sessao.id),
            "metodo": metodo,
            "valor": str(valor),
            "troco": str(troco),
        },
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    await fechar_se_paga(db, loja, sessao.id)
    return pag


async def estornar_pagamento(
    db: AsyncSession,
    *,
    loja: Loja,
    pagamento_id: uuid.UUID,
    motivo: str,
    usuario_id: uuid.UUID,
) -> Pagamento:
    """Desfaz um pagamento lançado errado (gerente ou dono), com a conta ainda
    aberta. Pix cobrado no PSP é devolvido ao pagador pelo próprio PSP.

    Pagamento de turno ainda aberto (de qualquer operador): sai do resumo daquele
    turno. Pagamento de turno já fechado: o fechamento fica como estava; se foi em
    dinheiro, a devolução sai da gaveta de quem estorna, como movimento
    "estorno" no turno aberto dele (exige caixa aberto)."""
    pag = await db.scalar(
        select(Pagamento)
        .where(Pagamento.loja_id == loja.id, Pagamento.id == pagamento_id)
        .with_for_update()
    )
    if pag is None:
        raise ErroApi("nao_encontrado", "Pagamento não encontrado.", 404)
    if pag.status != "pago":
        raise ErroApi("pagamento_nao_estornavel", "Só pagamentos pagos podem ser estornados.", 409)
    turno_origem = await db.get(CaixaTurno, pag.turno_id) if pag.turno_id is not None else None
    gaveta: CaixaTurno | None = None
    if turno_origem is not None and turno_origem.status == "fechado" and pag.metodo == "dinheiro":
        gaveta = await turno_aberto(db, loja.id, usuario_id)
        if gaveta is None:
            raise ErroApi(
                "turno_fechado",
                "Este pagamento é de um turno já fechado. "
                "Abra o seu caixa para devolver o dinheiro.",
                409,
            )
    sessao = await _travar_sessao(db, loja.id, pag.sessao_id)
    exigir_ativa(sessao)
    if pag.metodo == "cartao_online":
        from app.services import cartao

        try:
            await cartao.provider_da_loja(loja).estornar(pag.txid, pag.valor)
        except ErroPsp as e:
            raise cartao.erro_psp(e) from None
    elif pag.psp not in (None, "estatico"):
        from app.services.pix import erro_psp, provider_da_loja

        try:
            await provider_da_loja(loja).estornar(pag.txid, pag.valor)
        except ErroPsp as e:
            raise erro_psp(e) from None
    pag.status = "estornado"
    pag.estornado_em = datetime.now(UTC)
    pag.estornado_por = usuario_id
    pag.motivo_estorno = motivo
    if pag.metodo == "vale_presente":
        from app.services import vales

        await vales.devolver(db, loja, pag, usuario_id)
    if pag.metodo == "fiado":
        from app.services import fiado

        await fiado.desfazer_compra(db, loja, pag, usuario_id)
    if gaveta is not None:
        db.add(
            MovimentoCaixa(
                loja_id=loja.id,
                turno_id=gaveta.id,
                tipo="estorno",
                valor=pag.valor,
                motivo=f"Estorno de pagamento de turno anterior: {motivo}"[:200],
                usuario_id=usuario_id,
            )
        )
    await db.flush()
    await recalcular_pago(db, sessao)
    registrar(
        db,
        loja.id,
        "pagamento.estornado",
        ref_tabela="pagamento",
        ref_id=pag.id,
        usuario_id=usuario_id,
        dados={
            "metodo": pag.metodo,
            "valor": str(pag.valor),
            "motivo": motivo,
            "turno_origem_fechado": bool(turno_origem and turno_origem.status == "fechado"),
            "devolvido_do_turno": str(gaveta.id) if gaveta else None,
        },
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    for t in {pag.turno_id, gaveta.id if gaveta else None} - {None}:
        await publicar(loja.id, "turno.atualizado", turno_id=t)
    return pag


# --- Divisão ----------------------------------------------------------------------------


def dividir_igual(valor: Decimal, partes: int) -> list[Decimal]:
    """Divide em partes iguais em centavos; os centavos que sobram vão para as
    primeiras partes (a soma bate sempre com o valor)."""
    if partes < 1:
        raise ErroApi("partes_invalidas", "Informe ao menos 1 pessoa.", 422)
    centavos = int((valor * 100).to_integral_value())
    base, resto = divmod(centavos, partes)
    return [Decimal(base + (1 if i < resto else 0)) / 100 for i in range(partes)]


async def valor_dos_itens(
    db: AsyncSession, *, loja: Loja, sessao: Sessao, itens_ids: list[uuid.UUID]
) -> dict:
    """Quanto custam os itens escolhidos, com a taxa de serviço proporcional
    (se a conta cobra taxa). Desconto não entra: é da conta inteira."""
    if not itens_ids:
        raise ErroApi("sem_itens", "Escolha ao menos um item.", 422)
    itens = list(
        await db.scalars(
            select(PedidoItem)
            .join(
                Pedido,
                (Pedido.loja_id == PedidoItem.loja_id) & (Pedido.id == PedidoItem.pedido_id),
            )
            .where(
                PedidoItem.loja_id == loja.id,
                PedidoItem.id.in_(itens_ids),
                Pedido.sessao_id == sessao.id,
                Pedido.status != "cancelado",
                PedidoItem.status == "normal",
            )
        )
    )
    if len(itens) != len(set(itens_ids)):
        raise ErroApi("itens_invalidos", "Algum item não é desta conta ou foi cancelado.", 422)
    subtotal = arredondar(sum((i.total for i in itens), ZERO))
    taxa = ZERO
    if sessao.taxa_servico > 0:
        pct = Decimal(str(config_da_loja(loja).get("taxa_servico_pct") or "0"))
        taxa = arredondar(subtotal * pct / 100)
    valor = min(subtotal + taxa, pendente(sessao))
    descricao = ", ".join(
        f"{i.quantidade.normalize():f}× {i.nome_snapshot}"
        if i.unidade == "un"
        else f"{i.quantidade.normalize():f} kg {i.nome_snapshot}"
        for i in itens
    )
    return {
        "subtotal": str(subtotal),
        "taxa_servico": str(taxa),
        "valor": str(arredondar(valor)),
        "descricao": f"Itens: {descricao}"[:200],
    }


# --- Fechamento -------------------------------------------------------------------------


PEDIDO_EM_ABERTO = (
    "aguardando_confirmacao",
    "aguardando_pagamento",
    "recebido",
    "em_preparo",
    "pronto",
)


async def fechar_se_paga(db: AsyncSession, loja: Loja, sessao_id: uuid.UUID) -> bool:
    """Fechamento automático (config `fechar_conta_paga_auto`).

    Fecha a conta quando houve consumo, está toda paga e todos os pedidos já
    foram entregues (ou cancelados). Chamado depois de cada pagamento e de cada
    pedido entregue; se algo ainda falta, não faz nada. Devolve True se fechou.
    """
    if not config_da_loja(loja).get("fechar_conta_paga_auto", True):
        return False
    sessao = await _travar_sessao(db, loja.id, sessao_id)
    if sessao.status not in STATUS_SESSAO_ATIVA:
        await db.commit()  # solta a trava; nada mudou
        return False
    em_aberto = await db.scalar(
        select(func.count()).where(
            Pedido.loja_id == loja.id,
            Pedido.sessao_id == sessao.id,
            Pedido.status.in_(PEDIDO_EM_ABERTO),
        )
    )
    await _recalcular(db, loja, sessao)
    if em_aberto or sessao.total <= 0 or sessao.total_pago < sessao.total:
        await db.commit()  # solta a trava; nada mudou
        return False
    await _fechar(db, loja, sessao, None, automatico=True)
    return True


async def fechar_sessao(
    db: AsyncSession, *, loja: Loja, sessao_id: uuid.UUID, usuario_id: uuid.UUID
) -> Sessao:
    """Fecha a conta: exige total pago ≥ total e nenhum pedido aguardando
    confirmação. Chamados abertos são dados como atendidos."""
    sessao = await _travar_sessao(db, loja.id, sessao_id)
    if sessao.status not in STATUS_SESSAO_ATIVA:
        raise ErroApi("sessao_encerrada", "Este atendimento já foi encerrado.", 409)
    aguardando = await db.scalar(
        select(func.count()).where(
            Pedido.loja_id == loja.id,
            Pedido.sessao_id == sessao.id,
            Pedido.status.in_(("aguardando_confirmacao", "aguardando_pagamento")),
        )
    )
    if aguardando:
        raise ErroApi(
            "pedido_aguardando",
            "Há pedido aguardando confirmação ou pagamento. Resolva antes de fechar.",
            409,
        )
    await _recalcular(db, loja, sessao)
    if sessao.total_pago < sessao.total:
        raise ErroApi(
            "conta_pendente",
            "Ainda falta pagar parte da conta.",
            409,
            {"pendente": str(pendente(sessao))},
        )
    await _fechar(db, loja, sessao, usuario_id)
    return sessao


async def _fechar(
    db: AsyncSession,
    loja: Loja,
    sessao: Sessao,
    usuario_id: uuid.UUID | None,
    *,
    automatico: bool = False,
) -> None:
    agora = datetime.now(UTC)
    sessao.status = "fechada"
    sessao.fechada_em = agora
    sessao.fechada_por = usuario_id
    await db.execute(
        update(Chamado)
        .where(
            Chamado.loja_id == loja.id,
            Chamado.sessao_id == sessao.id,
            Chamado.status == "aberto",
        )
        .values(status="atendido", atendido_por=usuario_id, atendido_em=agora)
        .execution_options(synchronize_session=False)
    )
    from app.services.fidelidade import creditar
    from app.services.nfce import enfileirar
    from app.services.pix import cancelar_pendentes_da_sessao

    await cancelar_pendentes_da_sessao(db, loja, sessao)
    cashback = await creditar(db, loja, sessao)
    await enfileirar(db, loja, sessao)
    from app.services.promocoes import contar_uso

    await contar_uso(db, sessao)
    registrar(
        db,
        loja.id,
        "sessao.fechada",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={
            "total": str(sessao.total),
            "total_pago": str(sessao.total_pago),
            "automatico": automatico,
            "cashback": str(cashback),
        },
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    from app.services.fila_espera import mesa_liberada

    await mesa_liberada(db, loja.id, sessao.ponto_id)
    await db.commit()


async def reabrir_sessao(
    db: AsyncSession, *, loja: Loja, sessao_id: uuid.UUID, motivo: str, usuario_id: uuid.UUID
) -> Sessao:
    """Conta fechada por engano volta a ficar aberta, com os pagamentos como estão.

    Só no expediente atual (há caixa aberto desde antes do fechamento), com a mesa
    livre e sem NFC-e enviada. Cashback e uso do cupom são desfeitos e voltam a
    valer no novo fechamento."""
    motivo = motivo.strip()
    if len(motivo) < 3:
        raise ErroApi("motivo_obrigatorio", "Informe o motivo para reabrir a conta.", 422)
    ponto_id = await db.scalar(
        select(Sessao.ponto_id).where(Sessao.loja_id == loja.id, Sessao.id == sessao_id)
    )
    # Mesma ordem de trava de um pedido novo: primeiro o ponto, depois a conta.
    ponto = await db.scalar(
        select(PontoAtendimento)
        .where(PontoAtendimento.loja_id == loja.id, PontoAtendimento.id == ponto_id)
        .with_for_update()
    )
    if ponto is None:
        raise ErroApi("nao_encontrado", "Atendimento não encontrado.", 404)
    sessao = await _travar_sessao(db, loja.id, sessao_id)
    if sessao.status != "fechada" or sessao.fechada_em is None:
        raise ErroApi("conta_nao_fechada", "Esta conta não está fechada.", 409)
    fechada_em = sessao.fechada_em
    if not any(t.aberto_em <= fechada_em for t in await turnos_abertos(db, loja.id)):
        raise ErroApi(
            "fora_do_turno",
            "Só dá para reabrir uma conta fechada com o caixa que está aberto agora.",
            409,
        )
    if ponto.tipo == "mesa" and await sessao_ativa_do_ponto(db, ponto) is not None:
        raise ErroApi(
            "mesa_ocupada",
            f"{ponto.identificador} já tem outra conta aberta. Feche essa conta antes.",
            409,
        )
    from app.services.fidelidade import desfazer_credito
    from app.services.nfce import desistir_da_sessao
    from app.services.promocoes import desfazer_uso

    await desistir_da_sessao(db, loja, sessao)
    await desfazer_credito(db, loja, sessao)
    await desfazer_uso(db, sessao)
    sessao.status = "aberta"
    sessao.fechada_em = None
    sessao.fechada_por = None
    sessao.ultimo_movimento_em = datetime.now(UTC)
    registrar(
        db,
        loja.id,
        "sessao.reaberta",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={"motivo": motivo, "total": str(sessao.total)},
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    return sessao
