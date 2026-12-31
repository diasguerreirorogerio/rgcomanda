"""Fiado: o cliente cadastrado leva agora e paga depois.

- A compra é um pagamento com método `fiado`: quita a conta da mesa e aumenta a
  dívida do cliente, até o limite dele. Não é dinheiro recebido: fica fora do
  "total recebido" do turno.
- O recebimento (total ou parte) entra no turno de quem recebe. Em dinheiro,
  vira suprimento, para a gaveta bater no fechamento.
- Estornar o pagamento da conta tira o valor da dívida.
- Só gerente e dono cadastram clientes, mudam limites e ajustam a dívida.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import CaixaTurno, ClienteFiado, Loja, MovimentoCaixa, MovimentoFiado, Pagamento
from app.schemas.comum import arredondar
from app.services.eventos import publicar, registrar

ZERO = Decimal("0.00")
METODO = "fiado"


async def obter(
    db: AsyncSession, loja_id: uuid.UUID, cliente_id: uuid.UUID, *, travar: bool = False
) -> ClienteFiado:
    q = select(ClienteFiado).where(
        ClienteFiado.loja_id == loja_id,
        ClienteFiado.id == cliente_id,
        ClienteFiado.excluido.is_(False),
    )
    if travar:
        # Relê o saldo depois de pegar a trava, mesmo que já esteja na memória.
        q = q.with_for_update().execution_options(populate_existing=True)
    c = await db.scalar(q)
    if c is None:
        raise ErroApi("nao_encontrado", "Cliente não encontrado.", 404)
    return c


def disponivel(c: ClienteFiado) -> Decimal | None:
    """Quanto ainda pode comprar; None = sem limite."""
    return None if c.limite is None else max(ZERO, c.limite - c.saldo)


def _lancar(c: ClienteFiado, tipo: str, valor: Decimal, **extra: Any) -> MovimentoFiado:
    c.saldo = c.saldo + valor
    return MovimentoFiado(
        loja_id=c.loja_id, cliente_id=c.id, tipo=tipo, valor=valor, saldo_apos=c.saldo, **extra
    )


async def comprar(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao_id: uuid.UUID,
    cliente_id: uuid.UUID,
    valor: Decimal | None,
    usuario_id: uuid.UUID,
) -> Pagamento:
    """Põe a conta (ou parte dela) no fiado do cliente."""
    from app.services import caixa

    turno = await caixa.exigir_turno(db, loja.id, usuario_id)
    sessao = await caixa._travar_sessao(db, loja.id, sessao_id)
    caixa.exigir_ativa(sessao)
    await caixa._recalcular(db, loja, sessao)
    c = await obter(db, loja.id, cliente_id, travar=True)
    if not c.ativo:
        raise ErroApi("fiado_bloqueado", "O fiado deste cliente está bloqueado.", 409)
    falta = caixa.pendente(sessao)
    if falta <= 0:
        raise ErroApi("conta_paga", "Esta conta já está paga.", 409)
    valor = falta if valor is None else arredondar(valor)
    if valor <= 0:
        raise ErroApi("valor_invalido", "Informe um valor maior que zero.", 422)
    if valor > falta:
        raise ErroApi(
            "valor_maior_que_pendente",
            "O valor passa do que falta pagar.",
            422,
            {"pendente": str(falta)},
        )
    livre = disponivel(c)
    if livre is not None and valor > livre:
        raise ErroApi(
            "limite_fiado",
            f"Passa do limite do cliente. Ainda pode comprar R$ {livre:.2f}.".replace(
                f"{livre:.2f}", f"{livre:.2f}".replace(".", ",")
            ),
            409,
            {"disponivel": str(livre)},
        )
    agora = datetime.now(UTC)
    pag = Pagamento(
        loja_id=loja.id,
        sessao_id=sessao.id,
        turno_id=turno.id,
        metodo=METODO,
        valor=valor,
        status="pago",
        pago_em=agora,
        descricao=f"Fiado: {c.nome}",
        registrado_por=usuario_id,
    )
    db.add(pag)
    await db.flush()
    db.add(_lancar(c, "compra", valor, pagamento_id=pag.id, usuario_id=usuario_id))
    await caixa.recalcular_pago(db, sessao)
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
            "metodo": METODO,
            "valor": str(valor),
            "cliente_fiado_id": str(c.id),
        },
    )
    await db.commit()
    await caixa.avisar_sessao(loja.id, sessao, sessao.ponto_id)
    await caixa.fechar_se_paga(db, loja, sessao.id)
    return pag


async def desfazer_compra(
    db: AsyncSession, loja: Loja, pag: Pagamento, usuario_id: uuid.UUID | None
) -> None:
    """Estorno do pagamento da conta: o valor sai da dívida do cliente."""
    mov = await db.scalar(
        select(MovimentoFiado).where(
            MovimentoFiado.loja_id == loja.id,
            MovimentoFiado.pagamento_id == pag.id,
            MovimentoFiado.tipo == "compra",
        )
    )
    if mov is None:
        return
    c = await obter(db, loja.id, mov.cliente_id, travar=True)
    if c.saldo < pag.valor:
        raise ErroApi(
            "fiado_ja_recebido",
            "O cliente já pagou parte deste fiado, então ele não pode mais ser estornado.",
            409,
        )
    db.add(_lancar(c, "estorno", -pag.valor, pagamento_id=pag.id, usuario_id=usuario_id))


async def receber(
    db: AsyncSession,
    *,
    loja: Loja,
    cliente_id: uuid.UUID,
    valor: Decimal,
    metodo: str,
    saldo_visto: Decimal,
    usuario_id: uuid.UUID,
) -> ClienteFiado:
    """O cliente paga a dívida, toda ou em parte. `saldo_visto` é o que estava na
    tela: um toque repetido chega com o saldo antigo e não recebe duas vezes."""
    from app.services import caixa

    turno = await caixa.exigir_turno(db, loja.id, usuario_id)
    c = await obter(db, loja.id, cliente_id, travar=True)
    if c.saldo != saldo_visto:
        raise ErroApi(
            "saldo_mudou",
            "A dívida mudou desde que a tela abriu. Confira o valor e tente de novo.",
            409,
            {"saldo": str(c.saldo)},
        )
    if valor <= 0:
        raise ErroApi("valor_invalido", "Informe um valor maior que zero.", 422)
    if valor > c.saldo:
        raise ErroApi("valor_maior_que_divida", "O valor passa do que o cliente deve.", 422)
    mov = _lancar(c, "recebimento", -valor, metodo=metodo, turno_id=turno.id, usuario_id=usuario_id)
    db.add(mov)
    if metodo == "dinheiro":
        db.add(
            MovimentoCaixa(
                loja_id=loja.id,
                turno_id=turno.id,
                tipo="suprimento",
                valor=valor,
                motivo="Recebimento de fiado",
                usuario_id=usuario_id,
            )
        )
    await db.flush()
    registrar(
        db,
        loja.id,
        "fiado.recebido",
        ref_tabela="cliente_fiado",
        ref_id=c.id,
        usuario_id=usuario_id,
        dados={"valor": str(valor), "metodo": metodo},
    )
    await db.commit()
    await publicar(loja.id, "turno.atualizado", turno_id=turno.id)
    return c


async def ajustar(
    db: AsyncSession,
    *,
    loja: Loja,
    cliente_id: uuid.UUID,
    novo_saldo: Decimal,
    motivo: str,
    usuario_id: uuid.UUID,
) -> ClienteFiado:
    """Corrige a dívida (caderno antigo, perdão, erro). Não mexe no caixa."""
    c = await obter(db, loja.id, cliente_id, travar=True)
    diferenca = novo_saldo - c.saldo
    if diferenca == 0:
        raise ErroApi("sem_mudanca", "A dívida já é esse valor.", 422)
    antes = c.saldo
    db.add(_lancar(c, "ajuste", diferenca, motivo=motivo, usuario_id=usuario_id))
    registrar(
        db,
        loja.id,
        "fiado.ajuste",
        ref_tabela="cliente_fiado",
        ref_id=c.id,
        usuario_id=usuario_id,
        dados={"de": str(antes), "para": str(novo_saldo), "motivo": motivo},
    )
    await db.commit()
    return c


async def excluir(
    db: AsyncSession, *, loja: Loja, cliente_id: uuid.UUID, usuario_id: uuid.UUID
) -> None:
    """Apaga os dados pessoais (LGPD). Os valores ficam, para o caixa bater."""
    c = await obter(db, loja.id, cliente_id, travar=True)
    if c.saldo > 0:
        raise ErroApi("cliente_devendo", "Este cliente ainda deve. Receba ou ajuste antes.", 409)
    c.nome, c.telefone, c.observacao = "Cliente excluído", None, None
    c.ativo, c.excluido = False, True
    movs = (MovimentoFiado.loja_id == loja.id, MovimentoFiado.cliente_id == c.id)
    await db.execute(
        update(Pagamento)
        .where(
            Pagamento.loja_id == loja.id,
            Pagamento.id.in_(select(MovimentoFiado.pagamento_id).where(*movs)),
        )
        .values(descricao="Fiado")
        .execution_options(synchronize_session=False)
    )
    registrar(
        db,
        loja.id,
        "fiado.cliente_excluido",
        ref_tabela="cliente_fiado",
        ref_id=c.id,
        usuario_id=usuario_id,
    )
    await db.commit()


async def recebido_no_turno(db: AsyncSession, turno: CaixaTurno) -> list[dict[str, Any]]:
    from app.services.caixa import NOME_METODO

    linhas = await db.execute(
        select(MovimentoFiado.metodo, func.sum(-MovimentoFiado.valor), func.count())
        .where(
            MovimentoFiado.loja_id == turno.loja_id,
            MovimentoFiado.turno_id == turno.id,
            MovimentoFiado.tipo == "recebimento",
        )
        .group_by(MovimentoFiado.metodo)
        .order_by(MovimentoFiado.metodo)
    )
    return [
        {
            "metodo": m,
            "nome": NOME_METODO.get(m, m),
            "total": str(arredondar(Decimal(t))),
            "quantidade": n,
        }
        for m, t, n in linhas
    ]
