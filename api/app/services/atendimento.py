"""Operações do salão (Fase 6): confirmar e cancelar pedidos, cancelar itens,
transferir e juntar mesas. Todas geram evento de auditoria e avisam as telas."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import and_, func, inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import (
    Chamado,
    ImpressaoFeita,
    Loja,
    MovimentoEstoque,
    Pagamento,
    Pedido,
    PedidoItem,
    PontoAtendimento,
    Sessao,
)
from app.models.atendimento import STATUS_SESSAO_ATIVA
from app.schemas.comum import arredondar
from app.services import agendamento, estoque
from app.services.eventos import publicar, registrar
from app.services.pedido import _proximo_numero, avisar_pedido
from app.services.sessao import recalcular_sessao, sessao_ativa_do_ponto, sessao_para_pedido


async def _ponto_da_sessao(db: AsyncSession, sessao: Sessao) -> PontoAtendimento:
    return await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.loja_id == sessao.loja_id, PontoAtendimento.id == sessao.ponto_id
        )
    )


async def obter_sessao(db: AsyncSession, loja_id: uuid.UUID, sessao_id: uuid.UUID) -> Sessao:
    s = await db.scalar(select(Sessao).where(Sessao.loja_id == loja_id, Sessao.id == sessao_id))
    if s is None:
        raise ErroApi("nao_encontrado", "Atendimento não encontrado.", 404)
    return s


def exigir_ativa(sessao: Sessao) -> None:
    if sessao.status not in STATUS_SESSAO_ATIVA:
        raise ErroApi("sessao_encerrada", "Este atendimento já foi encerrado.", 409)


async def _itens(db: AsyncSession, pedido: Pedido) -> list[PedidoItem]:
    return list(
        await db.scalars(
            select(PedidoItem).where(
                PedidoItem.loja_id == pedido.loja_id, PedidoItem.pedido_id == pedido.id
            )
        )
    )


async def _recalcular(db: AsyncSession, loja: Loja, sessao: Sessao) -> None:
    ponto = await _ponto_da_sessao(db, sessao)
    await recalcular_sessao(db, sessao, loja, ponto.tipo)


async def avisar_sessao(loja_id: uuid.UUID, sessao: Sessao, *pontos: uuid.UUID) -> None:
    for ponto_id in dict.fromkeys(pontos):  # sem repetir, na ordem
        await publicar(loja_id, "sessao.atualizada", sessao_id=sessao.id, ponto_id=ponto_id)


# --- Confirmar ------------------------------------------------------------------------


async def confirmar_pedido(
    db: AsyncSession, *, loja: Loja, pedido: Pedido, usuario_id: uuid.UUID
) -> Pedido:
    """Pedido pelo QR aguardando aceite vai para a produção (ou direto para
    pronto, se nada precisa ser preparado)."""
    if pedido.status != "aguardando_confirmacao":
        raise ErroApi("pedido_ja_confirmado", "Este pedido não está aguardando confirmação.", 409)
    agora = datetime.now(UTC)
    itens = [i for i in await _itens(db, pedido) if i.status == "normal"]
    from app.services.pedido import liberar

    sessao = await obter_sessao(db, loja.id, pedido.sessao_id)
    liberar(
        pedido, loja, [i.setor_preparo for i in itens], agora, agendado=agendamento.agendado(sessao)
    )
    pedido.confirmado_em = agora
    registrar(
        db,
        loja.id,
        "pedido.confirmado",
        ref_tabela="pedido",
        ref_id=pedido.id,
        usuario_id=usuario_id,
        dados={"status": pedido.status},
    )
    if sessao.garcom_id is None:
        sessao.garcom_id = usuario_id
    await db.commit()
    await avisar_pedido(pedido, sessao.ponto_id, "pedido.atualizado")
    return pedido


# --- Cancelar ------------------------------------------------------------------------


async def _aplicar_cancelamento(
    db: AsyncSession,
    *,
    loja: Loja,
    pedido: Pedido,
    itens: list[PedidoItem],
    motivo: str,
    usuario_id: uuid.UUID,
) -> tuple[Sessao, estoque.Resultado]:
    agora = datetime.now(UTC)
    devolvido = await estoque.estornar_itens(db, loja.id, itens)
    for item in itens:
        item.status = "cancelado"
        item.motivo_cancelamento = motivo
        item.cancelado_por = usuario_id
    restantes = [i for i in await _itens(db, pedido) if i.status == "normal"]
    pedido.total = sum((i.total for i in restantes), Decimal("0.00"))
    if not restantes:
        pedido.status = "cancelado"
        pedido.cancelado_em = agora
    sessao = await obter_sessao(db, loja.id, pedido.sessao_id)
    sessao.ultimo_movimento_em = agora
    await db.flush()
    await _recalcular(db, loja, sessao)
    return sessao, devolvido


async def cancelar_item(
    db: AsyncSession, *, loja: Loja, item: PedidoItem, motivo: str, usuario_id: uuid.UUID
) -> tuple[Pedido, Sessao]:
    if item.status == "cancelado":
        raise ErroApi("item_ja_cancelado", "Este item já foi cancelado.", 409)
    pedido = await db.scalar(
        select(Pedido).where(Pedido.loja_id == loja.id, Pedido.id == item.pedido_id)
    )
    sessao = await obter_sessao(db, loja.id, pedido.sessao_id)
    exigir_ativa(sessao)
    sessao, devolvido = await _aplicar_cancelamento(
        db, loja=loja, pedido=pedido, itens=[item], motivo=motivo, usuario_id=usuario_id
    )
    registrar(
        db,
        loja.id,
        "item.cancelado",
        ref_tabela="pedido_item",
        ref_id=item.id,
        usuario_id=usuario_id,
        dados={
            "pedido_id": str(pedido.id),
            "numero": pedido.numero,
            "nome": item.nome_snapshot,
            "quantidade": str(item.quantidade),
            "total": str(item.total),
            "motivo": motivo,
        },
    )
    await db.commit()
    await estoque.avisar(loja.id, devolvido)
    await avisar_pedido(pedido, sessao.ponto_id, "pedido.atualizado")
    return pedido, sessao


async def cancelar_pedido(
    db: AsyncSession, *, loja: Loja, pedido: Pedido, motivo: str, usuario_id: uuid.UUID
) -> tuple[Pedido, Sessao]:
    """Cancela todos os itens (ex.: recusar um pedido falso pelo QR)."""
    if pedido.status == "cancelado":
        raise ErroApi("pedido_ja_cancelado", "Este pedido já foi cancelado.", 409)
    sessao = await obter_sessao(db, loja.id, pedido.sessao_id)
    exigir_ativa(sessao)
    itens = [i for i in await _itens(db, pedido) if i.status == "normal"]
    anterior = pedido.status
    sessao, devolvido = await _aplicar_cancelamento(
        db, loja=loja, pedido=pedido, itens=itens, motivo=motivo, usuario_id=usuario_id
    )
    registrar(
        db,
        loja.id,
        "pedido.cancelado",
        ref_tabela="pedido",
        ref_id=pedido.id,
        usuario_id=usuario_id,
        dados={
            "numero": pedido.numero,
            "status_anterior": anterior,
            "motivo": motivo,
            "itens": len(itens),
        },
    )
    await db.commit()
    await estoque.avisar(loja.id, devolvido)
    await avisar_pedido(pedido, sessao.ponto_id, "pedido.atualizado")
    return pedido, sessao


# --- Cortesia ------------------------------------------------------------------------


async def definir_cortesia(
    db: AsyncSession,
    *,
    loja: Loja,
    item: PedidoItem,
    motivo: str | None,
    usuario_id: uuid.UUID,
) -> Sessao:
    """Com motivo, o item sai de graça (a cozinha e o estoque não mudam); sem
    motivo, volta a ser cobrado."""
    pedido = await db.scalar(
        select(Pedido).where(Pedido.loja_id == loja.id, Pedido.id == item.pedido_id)
    )
    # Trava a conta e só depois lê o item: o caixa pode estar recebendo agora.
    await db.execute(
        select(Sessao.id)
        .where(Sessao.loja_id == loja.id, Sessao.id == pedido.sessao_id)
        .with_for_update()
    )
    sessao = await obter_sessao(db, loja.id, pedido.sessao_id)
    for x in (sessao, pedido, item):
        await db.refresh(x)
    exigir_ativa(sessao)
    if item.status == "cancelado":
        raise ErroApi("item_ja_cancelado", "Este item foi cancelado.", 409)
    if pedido.status == "aguardando_pagamento":
        raise ErroApi("pedido_aguardando", "O cliente está pagando este pedido agora.", 409)
    if motivo is not None:
        if item.cortesia_valor is not None:
            raise ErroApi("ja_cortesia", "Este item já é cortesia.", 409)
        if item.total <= 0:
            raise ErroApi("item_sem_valor", "Este item já sai de graça.", 409)
        valor = item.total
        item.cortesia_valor, item.cortesia_motivo = valor, motivo
        item.cortesia_por, item.cortesia_em = usuario_id, datetime.now(UTC)
        item.total = Decimal("0.00")
        pedido.total -= valor
    else:
        if item.cortesia_valor is None:
            raise ErroApi("nao_e_cortesia", "Este item não é cortesia.", 409)
        valor = item.cortesia_valor
        item.total = valor
        pedido.total += valor
        item.cortesia_valor = item.cortesia_motivo = None
        item.cortesia_por = item.cortesia_em = None
    sessao.ultimo_movimento_em = datetime.now(UTC)
    await db.flush()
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
        "item.cortesia" if motivo is not None else "item.cortesia_desfeita",
        ref_tabela="pedido_item",
        ref_id=item.id,
        usuario_id=usuario_id,
        dados={
            "pedido_id": str(pedido.id),
            "item": _descricao([item]),
            "valor": str(valor),
            **({"motivo": motivo} if motivo is not None else {}),
        },
    )
    await db.commit()
    await avisar_pedido(pedido, sessao.ponto_id, "pedido.atualizado")
    await avisar_sessao(loja.id, sessao, sessao.ponto_id)
    if sessao.total_pago > 0:
        from app.services.caixa import fechar_se_paga

        await fechar_se_paga(db, loja, sessao.id)
    return sessao


# --- Transferir e juntar --------------------------------------------------------------


def _online_nao_mistura() -> ErroApi:
    return ErroApi(
        "pedido_online", "Pedido online não pode ser transferido nem juntado com mesas.", 409
    )


async def transferir(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao: Sessao,
    destino: PontoAtendimento,
    usuario_id: uuid.UUID,
) -> Sessao:
    """Leva a conta inteira (pedidos e chamados) para outra mesa livre."""
    exigir_ativa(sessao)
    if sessao.entrega or destino.tipo == "online":
        raise _online_nao_mistura()
    if not destino.ativo:
        raise ErroApi("ponto_inativo", "Esse ponto está desativado.", 409)
    if destino.id == sessao.ponto_id:
        raise ErroApi("mesmo_ponto", "O atendimento já está nesse ponto.", 409)
    # Trava as duas mesas para ninguém abrir conta no destino no meio da troca.
    await db.execute(
        select(PontoAtendimento.id)
        .where(
            PontoAtendimento.loja_id == loja.id,
            PontoAtendimento.id.in_([sessao.ponto_id, destino.id]),
        )
        .order_by(PontoAtendimento.id)
        .with_for_update()
    )
    if destino.tipo == "mesa" and await sessao_ativa_do_ponto(db, destino) is not None:
        raise ErroApi(
            "mesa_ocupada",
            f"{destino.identificador} já tem conta aberta. Use “Juntar mesas”.",
            409,
        )
    origem_id = sessao.ponto_id
    sessao.ponto_id = destino.id
    sessao.ultimo_movimento_em = datetime.now(UTC)
    await db.flush()
    await recalcular_sessao(db, sessao, loja, destino.tipo)  # taxa só vale em mesa
    registrar(
        db,
        loja.id,
        "sessao.transferida",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={
            "de": str(origem_id),
            "para": str(destino.id),
            "para_identificador": destino.identificador,
        },
    )
    await db.commit()
    await avisar_sessao(loja.id, sessao, origem_id, destino.id)
    return sessao


def _descricao(itens: list[PedidoItem]) -> str:
    return ", ".join(f"{i.quantidade.normalize():f}× {i.nome_snapshot}" for i in itens)[:300]


async def _dividir(db: AsyncSession, item: PedidoItem, quantidade: Decimal) -> PedidoItem:
    """Tira `quantidade` do item e devolve um item novo, no mesmo pedido, com
    ela. Valores e baixas de estoque são repartidos: a soma dos dois é a mesma."""

    def parte(valor: Decimal) -> Decimal:
        return arredondar(valor * quantidade / item.quantidade)

    copiar = {
        c.key: getattr(item, c.key)
        for c in inspect(PedidoItem).column_attrs
        if c.key not in ("id", "atualizado_em")
    }
    novo = PedidoItem(**copiar)
    novo.quantidade = quantidade
    novo.total = parte(item.total)
    if item.cortesia_valor is not None:
        novo.cortesia_valor = parte(item.cortesia_valor)
        item.cortesia_valor -= novo.cortesia_valor
    db.add(novo)
    await db.flush()
    # Se um dos dois for cancelado depois, só a parte dele volta ao estoque.
    movimentos = await db.scalars(
        select(MovimentoEstoque).where(
            MovimentoEstoque.loja_id == item.loja_id, MovimentoEstoque.pedido_item_id == item.id
        )
    )
    for m in movimentos.all():
        q = (m.quantidade * quantidade / item.quantidade).quantize(Decimal("0.001"))
        db.add(
            MovimentoEstoque(
                loja_id=m.loja_id,
                insumo_id=m.insumo_id,
                tipo=m.tipo,
                quantidade=q,
                saldo_apos=m.saldo_apos,
                motivo=m.motivo,
                pedido_item_id=novo.id,
                usuario_id=m.usuario_id,
                criado_em=m.criado_em,
            )
        )
        m.quantidade -= q
        m.saldo_apos -= q
    item.quantidade -= quantidade
    item.total -= novo.total
    await db.flush()
    return novo


async def _separar(
    db: AsyncSession, loja: Loja, pedido: Pedido, itens: list[PedidoItem], destino_id: uuid.UUID
) -> Pedido:
    """Leva `itens` do pedido para a conta de destino. Foi o pedido inteiro: ele
    muda de conta com o mesmo número. Só parte: vira um pedido novo, na mesma
    etapa e com os mesmos horários, sem imprimir de novo na cozinha."""
    normais = [i for i in await _itens(db, pedido) if i.status == "normal"]
    if len(itens) == len(normais):
        pedido.sessao_id = destino_id
        return pedido
    data_ref, numero = await _proximo_numero(db, loja, datetime.now(UTC))
    novo = Pedido(
        loja_id=loja.id,
        sessao_id=destino_id,
        data_ref=data_ref,
        numero=numero,
        origem=pedido.origem,
        status=pedido.status,
        observacao=pedido.observacao,
        nome_cliente=pedido.nome_cliente,
        urgente=pedido.urgente,
        total=sum((i.total for i in itens), Decimal("0.00")),
        idempotency_key=f"mover:{uuid.uuid4()}",
        criado_por=pedido.criado_por,
        dispositivo_hash=pedido.dispositivo_hash,
        criado_em=pedido.criado_em,
        confirmado_em=pedido.confirmado_em,
        preparo_em=pedido.preparo_em,
        pronto_em=pedido.pronto_em,
        entregue_em=pedido.entregue_em,
    )
    db.add(novo)
    await db.flush()
    for i in itens:
        i.pedido_id = novo.id
    pedido.total -= novo.total
    impressas = await db.scalars(
        select(ImpressaoFeita.impressora_id).where(
            ImpressaoFeita.loja_id == loja.id, ImpressaoFeita.pedido_id == pedido.id
        )
    )
    db.add_all(
        ImpressaoFeita(loja_id=loja.id, impressora_id=i, pedido_id=novo.id) for i in impressas
    )
    return novo


async def mover_itens(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao: Sessao,
    destino: PontoAtendimento,
    item_ids: list[uuid.UUID],
    usuario_id: uuid.UUID,
    quantidades: dict[uuid.UUID, Decimal] | None = None,
) -> Sessao:
    """Passa itens lançados na mesa errada (ou de quem trocou de mesa) para a
    conta de outra mesa, abrindo a conta se a mesa estiver livre. `quantidades`
    leva só uma parte do item (ex.: 1 de 3); sem ela, o item vai inteiro."""
    if sessao.entrega or destino.tipo == "online":
        raise _online_nao_mistura()
    if destino.tipo != "mesa":
        raise ErroApi("destino_invalido", "Escolha uma mesa como destino.", 409)
    if not destino.ativo:
        raise ErroApi("ponto_inativo", "Esse ponto está desativado.", 409)
    if destino.id == sessao.ponto_id:
        raise ErroApi("mesmo_ponto", "O item já está nessa mesa.", 409)
    await db.execute(
        select(PontoAtendimento.id)
        .where(
            PontoAtendimento.loja_id == loja.id,
            PontoAtendimento.id.in_([sessao.ponto_id, destino.id]),
        )
        .order_by(PontoAtendimento.id)
        .with_for_update()
    )
    conta = await sessao_para_pedido(db, destino)
    # Trava as duas contas na mesma ordem: o caixa pode estar recebendo agora.
    await db.execute(
        select(Sessao.id)
        .where(Sessao.loja_id == loja.id, Sessao.id.in_([sessao.id, conta.id]))
        .order_by(Sessao.id)
        .with_for_update()
    )
    await db.refresh(sessao)
    await db.refresh(conta)
    exigir_ativa(sessao)
    exigir_ativa(conta)

    linhas = (
        await db.execute(
            select(PedidoItem, Pedido)
            .join(
                Pedido,
                and_(Pedido.loja_id == PedidoItem.loja_id, Pedido.id == PedidoItem.pedido_id),
            )
            .where(
                PedidoItem.loja_id == loja.id,
                PedidoItem.id.in_(item_ids),
                Pedido.sessao_id == sessao.id,
            )
            .order_by(Pedido.criado_em, PedidoItem.criado_em)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    if len(linhas) != len(set(item_ids)):
        raise ErroApi("nao_encontrado", "Item não encontrado nesta conta.", 404)
    por_pedido: dict[uuid.UUID, tuple[Pedido, list[PedidoItem]]] = {}
    movidos_itens: list[PedidoItem] = []
    for item, pedido in linhas:
        if item.status == "cancelado":
            raise ErroApi("item_ja_cancelado", "Item cancelado não muda de mesa.", 409)
        if item.rodizio:
            raise ErroApi("item_do_rodizio", "Item incluso no rodízio não muda de mesa.", 409)
        if pedido.status in ("aguardando_confirmacao", "aguardando_pagamento"):
            raise ErroApi(
                "pedido_aguardando", "Confirme o pedido antes de passar itens para outra mesa.", 409
            )
        qtd = (quantidades or {}).get(item.id, item.quantidade)
        if qtd != item.quantidade:
            if item.unidade == "kg":
                raise ErroApi("item_por_peso", "Item por peso só pode ir inteiro.", 422)
            if qtd < 1 or qtd > item.quantidade or qtd % 1:
                raise ErroApi(
                    "quantidade_invalida",
                    f"{item.nome_snapshot}: escolha de 1 a {item.quantidade.normalize():f}.",
                    422,
                )
            item = await _dividir(db, item, qtd)
        movidos_itens.append(item)
        por_pedido.setdefault(pedido.id, (pedido, []))[1].append(item)

    movidos = [
        await _separar(db, loja, pedido, itens, conta.id) for pedido, itens in por_pedido.values()
    ]
    agora = datetime.now(UTC)
    sessao.ultimo_movimento_em = conta.ultimo_movimento_em = agora
    conta.alerta_inatividade_em = None
    if conta.garcom_id is None:
        conta.garcom_id = sessao.garcom_id or usuario_id
    await db.flush()
    await _recalcular(db, loja, sessao)
    await _recalcular(db, loja, conta)
    if sessao.total_pago > sessao.total:
        raise ErroApi(
            "pago_maior_que_total",
            "Já foi pago mais do que sobraria nesta conta. Estorne um pagamento antes.",
            409,
        )
    origem = await _ponto_da_sessao(db, sessao)
    registrar(
        db,
        loja.id,
        "item.movido",
        ref_tabela="sessao",
        ref_id=sessao.id,
        usuario_id=usuario_id,
        dados={
            "item": _descricao(movidos_itens),
            "de_mesa": origem.identificador,
            "para_mesa": destino.identificador,
            "destino_id": str(conta.id),
        },
    )
    await db.commit()
    for pedido in movidos:
        await avisar_pedido(pedido, destino.id, "pedido.atualizado")
    await avisar_sessao(loja.id, sessao, origem.id)
    await avisar_sessao(loja.id, conta, destino.id)
    if sessao.total_pago > 0:
        # O que ficou pode já estar todo pago e entregue.
        from app.services.caixa import fechar_se_paga

        await fechar_se_paga(db, loja, sessao.id)
    return sessao


async def juntar(
    db: AsyncSession,
    *,
    loja: Loja,
    destino: Sessao,
    origens: list[Sessao],
    usuario_id: uuid.UUID,
) -> Sessao:
    """Junta as contas de outras mesas na conta de destino. As contas de
    origem ficam canceladas (vazias), com o registro de para onde foram."""
    exigir_ativa(destino)
    if destino.entrega or any(o.entrega for o in origens):
        raise _online_nao_mistura()
    if any(o.cashback_usado > 0 for o in origens):
        raise ErroApi(
            "cashback_em_uso", "Desfaça o cashback usado na mesa de origem antes de juntar.", 409
        )
    if not origens:
        raise ErroApi("sem_origem", "Escolha ao menos uma mesa para juntar.", 400)
    for o in origens:
        exigir_ativa(o)
        if o.id == destino.id:
            raise ErroApi("mesma_sessao", "Não dá para juntar uma conta com ela mesma.", 409)
    rodizios = {s.rodizio_id for s in (destino, *origens) if s.rodizio_id}
    if len(rodizios) > 1:
        raise ErroApi(
            "rodizios_diferentes", "As mesas estão em rodízios diferentes. Ajuste antes.", 409
        )
    ids = [o.id for o in origens]
    agora = datetime.now(UTC)
    for modelo in (Pedido, Chamado, Pagamento):
        await db.execute(
            update(modelo)
            .where(modelo.loja_id == loja.id, modelo.sessao_id.in_(ids))
            .values(sessao_id=destino.id)
            .execution_options(synchronize_session=False)
        )
    for o in origens:
        destino.desconto += o.desconto
        if o.nome_cliente and not destino.nome_cliente:
            destino.nome_cliente = o.nome_cliente
        if o.nota_interna:
            notas = [n for n in (destino.nota_interna, o.nota_interna) if n]
            destino.nota_interna = " / ".join(notas)[:200]
        if o.pessoas:
            destino.pessoas = min(99, (destino.pessoas or 0) + o.pessoas)
        if o.rodizio_id:
            # O rodízio vai junto: soma as pessoas e o valor já combinado.
            destino.rodizio_id = o.rodizio_id
            destino.rodizio_adultos += o.rodizio_adultos
            destino.rodizio_criancas += o.rodizio_criancas
            destino.rodizio_valor += o.rodizio_valor
            o.rodizio_id = None
            o.rodizio_adultos = o.rodizio_criancas = 0
            o.rodizio_valor = Decimal("0.00")
        o.couvert = o.consumacao_complemento = Decimal("0.00")
        o.status = "cancelada"
        o.fechada_em = agora
        o.subtotal = o.taxa_servico = o.desconto = o.total = o.total_pago = Decimal("0.00")
    destino.ultimo_movimento_em = agora
    if await db.scalar(
        select(func.count())
        .select_from(Chamado)
        .where(
            Chamado.loja_id == loja.id,
            Chamado.sessao_id == destino.id,
            Chamado.tipo == "conta",
            Chamado.status == "aberto",
        )
    ):
        destino.status = "conta_solicitada"
    await db.flush()
    await _recalcular(db, loja, destino)
    pago = await db.scalar(
        select(func.coalesce(func.sum(Pagamento.valor), 0)).where(
            Pagamento.loja_id == loja.id,
            Pagamento.sessao_id == destino.id,
            Pagamento.status == "pago",
        )
    )
    destino.total_pago = Decimal(pago).quantize(Decimal("0.01"))
    registrar(
        db,
        loja.id,
        "sessao.juntada",
        ref_tabela="sessao",
        ref_id=destino.id,
        usuario_id=usuario_id,
        dados={"origens": [str(i) for i in ids]},
    )
    pontos = [o.ponto_id for o in origens]
    await db.commit()
    await avisar_sessao(loja.id, destino, destino.ponto_id, *pontos)
    return destino
