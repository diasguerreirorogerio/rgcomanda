"""Vale-presente: crédito vendido online (ou no balcão) para dar de presente e
usar como pagamento na comanda.

- Venda online em `/v/<slug>`: o comprador escolhe o valor e paga por Pix. Com
  PSP, o vale ativa sozinho quando o Pix é confirmado (webhook ou conciliação,
  nunca pelo navegador). Com Pix estático, a loja confirma à mão no admin.
- Venda no balcão: o caixa registra a forma de pagamento; em dinheiro, o valor
  entra na gaveta como suprimento do turno aberto.
- Uso no caixa: o código do vale paga a conta, total ou em parte; o que sobra
  fica no vale para a próxima vez. Estornar o pagamento devolve o saldo.
- O código (`XXXX-XXXX-XXXX`) é o segredo do vale: quem tem o código usa.

Config da loja (`loja.config["vales"]`): `ativo`, `valores` sugeridos,
`valor_min`, `valor_max`, `validade_meses`.
"""

import logging
import re
import secrets
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, MovimentoCaixa, MovimentoVale, Pagamento, ValePresente
from app.schemas.comum import arredondar
from app.services import pix
from app.services.eventos import publicar, registrar
from app.services.fidelidade import mascarar, normalizar_telefone
from app.services.pagamento.base import ErroPsp
from app.services.pagamento.brcode import brcode_estatico

log = logging.getLogger("app.vales")

ZERO = Decimal("0.00")
ALFABETO = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"  # sem 0/O, 1/I/L
EXPIRA_PIX_S = 1800
FORMAS_BALCAO = ("dinheiro", "pix_balcao", "credito", "debito", "outro")
PADRAO: dict[str, Any] = {
    "ativo": False,
    "valores": ["50.00", "100.00", "150.00"],
    "valor_min": "20.00",
    "valor_max": "1000.00",
    "validade_meses": 12,
}


def config_vales(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("vales") or {})}


def gerar_codigo() -> str:
    bruto = "".join(secrets.choice(ALFABETO) for _ in range(12))
    return f"{bruto[:4]}-{bruto[4:8]}-{bruto[8:]}"


def normalizar_codigo(codigo: str) -> str:
    d = re.sub(r"[^0-9A-Za-z]", "", codigo or "").upper()
    if len(d) != 12:
        raise ErroApi("vale_invalido", "O código do vale tem 12 letras e números.", 422)
    return f"{d[:4]}-{d[4:8]}-{d[8:]}"


def _somar_meses(d: date, meses: int) -> date:
    ano, mes = divmod(d.month - 1 + meses, 12)
    ano += d.year
    mes += 1
    for dia in (d.day, 30, 29, 28):
        try:
            return date(ano, mes, dia)
        except ValueError:
            continue
    return date(ano, mes, 28)


def hoje(loja: Loja) -> date:
    return datetime.now(UTC).astimezone(ZoneInfo(loja.fuso)).date()


def publico(loja: Loja) -> dict[str, Any]:
    c = config_vales(loja)
    return {
        "ativo": bool(c["ativo"]) and pix.pix_ativo(loja),
        "nome": loja.nome,
        "logo_url": loja.logo_url,
        "cor_primaria": loja.cor_primaria,
        "valores": c["valores"],
        "valor_min": c["valor_min"],
        "valor_max": c["valor_max"],
        "validade_meses": c["validade_meses"],
    }


def saida(v: ValePresente, *, completo: bool = True, mostrar_codigo: bool = True) -> dict:
    pago = v.status != "pendente"
    base: dict[str, Any] = {
        "id": str(v.id),
        "valor": str(v.valor),
        "saldo": str(v.saldo),
        "status": v.status,
        "origem": v.origem,
        "presenteado_nome": v.presenteado_nome,
        "mensagem": v.mensagem,
        "validade": v.validade.isoformat(),
        "codigo": v.codigo if (mostrar_codigo and pago) else None,
        "pago_em": v.pago_em.isoformat() if v.pago_em else None,
        "criado_em": v.criado_em.isoformat() if v.criado_em else None,
    }
    if v.status == "pendente":
        base["pix"] = {
            "modo": "estatico" if v.psp == "estatico" else "psp",
            "copia_cola": v.copia_cola,
            "qr_base64": v.qr_base64,
            "expira_em": v.expira_em.isoformat() if v.expira_em else None,
        }
    if completo:
        base.update(
            comprador_nome=v.comprador_nome,
            comprador_telefone=v.comprador_telefone,
            forma_pagamento=v.forma_pagamento,
            psp=v.psp,
            motivo_cancelamento=v.motivo_cancelamento,
        )
    else:
        base["comprador_nome"] = v.comprador_nome
        base["comprador_telefone"] = (
            mascarar(v.comprador_telefone) if v.comprador_telefone else None
        )
    return base


def _valor_permitido(loja: Loja, valor: Decimal) -> Decimal:
    c = config_vales(loja)
    valor = arredondar(valor)
    minimo, maximo = Decimal(str(c["valor_min"])), Decimal(str(c["valor_max"]))
    if valor < minimo or valor > maximo:
        raise ErroApi(
            "valor_fora_da_faixa",
            f"O vale vai de R$ {minimo:.2f} a R$ {maximo:.2f}.".replace(".", ","),
            422,
            {"valor_min": str(minimo), "valor_max": str(maximo)},
        )
    return valor


def _mov(v: ValePresente, tipo: str, valor: Decimal, **extra: Any) -> MovimentoVale:
    return MovimentoVale(
        loja_id=v.loja_id, vale_id=v.id, tipo=tipo, valor=valor, saldo_apos=v.saldo, **extra
    )


async def _novo(
    db: AsyncSession,
    loja: Loja,
    *,
    valor: Decimal,
    origem: str,
    comprador_nome: str,
    comprador_telefone: str | None,
    presenteado_nome: str | None,
    mensagem: str | None,
) -> ValePresente:
    c = config_vales(loja)
    nome = " ".join(comprador_nome.split())
    if len(nome) < 2:
        raise ErroApi("nome_invalido", "Informe o nome de quem compra.", 422)
    tel = normalizar_telefone(comprador_telefone) if comprador_telefone else None
    for _ in range(5):  # código repetido na loja é quase impossível; tenta de novo
        codigo = gerar_codigo()
        existe = await db.scalar(
            select(ValePresente.id).where(
                ValePresente.loja_id == loja.id, ValePresente.codigo == codigo
            )
        )
        if existe is None:
            break
    v = ValePresente(
        loja_id=loja.id,
        codigo=codigo,
        valor=valor,
        saldo=ZERO,
        status="pendente",
        origem=origem,
        comprador_nome=nome[:60],
        comprador_telefone=tel,
        presenteado_nome=" ".join((presenteado_nome or "").split())[:60] or None,
        mensagem=(mensagem or "").strip()[:200] or None,
        validade=_somar_meses(hoje(loja), int(c["validade_meses"])),
        token=secrets.token_urlsafe(24),
    )
    db.add(v)
    await db.flush()
    return v


def _ativar(
    v: ValePresente, quando: datetime, usuario_id: uuid.UUID | None = None
) -> MovimentoVale:
    v.status = "ativo"
    v.saldo = v.valor
    v.pago_em = quando
    return _mov(v, "ativacao", v.valor, usuario_id=usuario_id)


async def comprar_online(
    db: AsyncSession,
    loja: Loja,
    *,
    valor: Decimal,
    comprador_nome: str,
    comprador_telefone: str,
    presenteado_nome: str | None,
    mensagem: str | None,
) -> ValePresente:
    if not config_vales(loja)["ativo"]:
        raise ErroApi("vales_desligados", "Esta loja não vende vale-presente pelo link.", 404)
    if not pix.pix_ativo(loja):
        raise ErroApi("pix_desligado", "Esta loja ainda não recebe Pix pelo sistema.", 409)
    valor = _valor_permitido(loja, valor)
    v = await _novo(
        db,
        loja,
        valor=valor,
        origem="online",
        comprador_nome=comprador_nome,
        comprador_telefone=comprador_telefone,
        presenteado_nome=presenteado_nome,
        mensagem=mensagem,
    )
    cfg = pix.config_pix(loja)
    agora = datetime.now(UTC)
    if cfg["modo"] == "estatico":
        v.psp = "estatico"
        v.txid = pix.gerar_txid(25)
        v.copia_cola = brcode_estatico(
            chave=cfg["chave"],
            nome=cfg.get("nome_recebedor") or loja.nome,
            cidade=cfg.get("cidade") or "BRASIL",
            valor=valor,
            txid=v.txid,
        )
        v.expira_em = agora + timedelta(seconds=EXPIRA_PIX_S)
    else:
        provider = pix.provider_da_loja(loja)
        v.psp = provider.nome
        v.txid = pix.gerar_txid(32)
        try:
            cob = await provider.criar_cobranca(
                valor, v.txid, EXPIRA_PIX_S, f"{loja.nome} - vale-presente"
            )
        except ErroPsp as e:
            raise pix.erro_psp(e) from None
        v.copia_cola, v.expira_em = cob.copia_cola, cob.expira_em
    v.forma_pagamento = "pix_online"
    v.qr_base64 = pix.qr_base64(v.copia_cola)
    registrar(
        db,
        loja.id,
        "vale.criado",
        ref_tabela="vale_presente",
        ref_id=v.id,
        dados={"origem": "online", "valor": str(valor), "psp": v.psp},
    )
    return v


async def vender_no_balcao(
    db: AsyncSession,
    loja: Loja,
    *,
    valor: Decimal,
    forma_pagamento: str,
    comprador_nome: str,
    comprador_telefone: str | None,
    presenteado_nome: str | None,
    mensagem: str | None,
    usuario_id: uuid.UUID,
) -> ValePresente:
    from app.services.caixa import turno_aberto

    if forma_pagamento not in FORMAS_BALCAO:
        raise ErroApi("metodo_invalido", "Forma de pagamento inválida.", 422)
    valor = _valor_permitido(loja, valor)
    turno = await turno_aberto(db, loja.id, usuario_id)
    if forma_pagamento == "dinheiro" and turno is None:
        raise ErroApi("turno_fechado", "Abra o seu caixa para receber o vale em dinheiro.", 409)
    v = await _novo(
        db,
        loja,
        valor=valor,
        origem="balcao",
        comprador_nome=comprador_nome,
        comprador_telefone=comprador_telefone,
        presenteado_nome=presenteado_nome,
        mensagem=mensagem,
    )
    v.forma_pagamento = forma_pagamento
    v.vendido_por = usuario_id
    db.add(_ativar(v, datetime.now(UTC), usuario_id))
    if forma_pagamento == "dinheiro" and turno is not None:
        db.add(
            MovimentoCaixa(
                loja_id=loja.id,
                turno_id=turno.id,
                tipo="suprimento",
                valor=valor,
                motivo=f"Venda de vale-presente {v.codigo[-4:]}",
                usuario_id=usuario_id,
            )
        )
    registrar(
        db,
        loja.id,
        "vale.vendido",
        ref_tabela="vale_presente",
        ref_id=v.id,
        usuario_id=usuario_id,
        dados={"origem": "balcao", "valor": str(valor), "forma": forma_pagamento},
    )
    return v


async def confirmar_pagamento(
    db: AsyncSession,
    loja: Loja,
    v: ValePresente,
    *,
    usuario_id: uuid.UUID | None,
    pago_em: datetime | None = None,
) -> bool:
    """Pendente → ativo. Idempotente: devolve False se já estava pago."""
    if v.status != "pendente":
        return False
    db.add(_ativar(v, pago_em or datetime.now(UTC), usuario_id))
    registrar(
        db,
        loja.id,
        "vale.pago",
        ref_tabela="vale_presente",
        ref_id=v.id,
        usuario_id=usuario_id,
        dados={"manual": usuario_id is not None, "valor": str(v.valor)},
    )
    await db.flush()
    return True


async def processar_txid(db: AsyncSession, loja: Loja, txid: str) -> str | None:
    """Vale com este txid (webhook ou conciliação): consulta o PSP e ativa se pago.
    Devolve None quando o txid não é de um vale."""
    v = await db.scalar(
        select(ValePresente)
        .where(ValePresente.loja_id == loja.id, ValePresente.txid == txid)
        .with_for_update()
    )
    if v is None:
        return None
    if v.status != "pendente":
        await db.commit()
        return "pago" if v.status in ("ativo", "expirado") else v.status
    if v.psp in (None, "estatico"):
        await db.commit()
        return "pendente"
    try:
        consulta = await pix.provider_da_loja(loja).consultar(txid)
    except ErroPsp as e:
        log.warning("vale_consulta_falhou", extra={"txid": txid, "erro": str(e)})
        await db.commit()
        return "pendente"
    if consulta.status == "paga":
        await confirmar_pagamento(db, loja, v, usuario_id=None, pago_em=consulta.pago_em)
        await db.commit()
        await publicar(loja.id, "vale.pago", vale_id=v.id)
        return "pago"
    await db.commit()
    return "pendente"


async def conciliar(db: AsyncSession, loja: Loja) -> int:
    """Vales pendentes com PSP: consulta cada um (o worker roda a cada 2 min)."""
    limite = datetime.now(UTC) - timedelta(days=2)
    txids = list(
        await db.scalars(
            select(ValePresente.txid).where(
                ValePresente.loja_id == loja.id,
                ValePresente.status == "pendente",
                ValePresente.psp.not_in(("estatico",)),
                ValePresente.txid.is_not(None),
                ValePresente.criado_em >= limite,
            )
        )
    )
    await db.commit()
    pagos = 0
    for txid in txids:
        if await processar_txid(db, loja, txid) == "pago":
            pagos += 1
    return pagos


async def por_codigo(
    db: AsyncSession, loja: Loja, codigo: str, *, travar: bool = False
) -> ValePresente:
    q = select(ValePresente).where(
        ValePresente.loja_id == loja.id, ValePresente.codigo == normalizar_codigo(codigo)
    )
    v = await db.scalar(q.with_for_update() if travar else q)
    if v is None:
        raise ErroApi("vale_nao_encontrado", "Vale não encontrado. Confira o código.", 404)
    return v


def exigir_usavel(loja: Loja, v: ValePresente) -> None:
    if v.status == "pendente":
        raise ErroApi("vale_nao_pago", "Este vale ainda não foi pago.", 409)
    if v.status == "cancelado":
        raise ErroApi("vale_cancelado", "Este vale foi cancelado.", 409)
    if v.status == "expirado" or v.validade < hoje(loja):
        raise ErroApi("vale_vencido", f"Este vale venceu em {v.validade:%d/%m/%Y}.", 409)
    if v.saldo <= 0:
        raise ErroApi("vale_sem_saldo", "Este vale já foi todo usado.", 409)


async def usar(
    db: AsyncSession,
    *,
    loja: Loja,
    sessao_id: uuid.UUID,
    codigo: str,
    valor: Decimal | None,
    usuario_id: uuid.UUID,
) -> Pagamento:
    """Paga a conta com o vale (até o saldo do vale e o que falta pagar)."""
    from app.services import caixa

    turno = await caixa.exigir_turno(db, loja.id, usuario_id)
    sessao = await caixa._travar_sessao(db, loja.id, sessao_id)
    caixa.exigir_ativa(sessao)
    await caixa._recalcular(db, loja, sessao)
    v = await por_codigo(db, loja, codigo, travar=True)
    exigir_usavel(loja, v)
    falta = caixa.pendente(sessao)
    if falta <= 0:
        raise ErroApi("conta_paga", "Esta conta já está paga.", 409)
    usado = min(v.saldo, falta, arredondar(valor) if valor else falta)
    if usado <= 0:
        raise ErroApi("valor_invalido", "Informe um valor maior que zero.", 422)
    agora = datetime.now(UTC)
    pag = Pagamento(
        loja_id=loja.id,
        sessao_id=sessao.id,
        turno_id=turno.id,
        metodo="vale_presente",
        valor=usado,
        status="pago",
        pago_em=agora,
        descricao=f"Vale {v.codigo[-4:]}",
        registrado_por=usuario_id,
    )
    db.add(pag)
    await db.flush()
    v.saldo = v.saldo - usado
    db.add(_mov(v, "uso", -usado, pagamento_id=pag.id, usuario_id=usuario_id))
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
            "metodo": "vale_presente",
            "valor": str(usado),
            "vale_id": str(v.id),
        },
    )
    await db.commit()
    await caixa.avisar_sessao(loja.id, sessao, sessao.ponto_id)
    await caixa.fechar_se_paga(db, loja, sessao.id)
    return pag


async def devolver(
    db: AsyncSession, loja: Loja, pag: Pagamento, usuario_id: uuid.UUID | None
) -> None:
    """Estorno de um pagamento com vale: o valor volta para o vale."""
    mov = await db.scalar(
        select(MovimentoVale).where(
            MovimentoVale.loja_id == loja.id,
            MovimentoVale.pagamento_id == pag.id,
            MovimentoVale.tipo == "uso",
        )
    )
    if mov is None:
        return
    v = await db.scalar(
        select(ValePresente)
        .where(ValePresente.loja_id == loja.id, ValePresente.id == mov.vale_id)
        .with_for_update()
    )
    if v is None:
        return
    v.saldo = min(v.valor, v.saldo + pag.valor)
    if v.status == "expirado" and v.validade >= hoje(loja):
        v.status = "ativo"
    db.add(_mov(v, "estorno", pag.valor, pagamento_id=pag.id, usuario_id=usuario_id))


async def cancelar(
    db: AsyncSession, loja: Loja, v: ValePresente, *, motivo: str, usuario_id: uuid.UUID
) -> ValePresente:
    """Cancela o vale (o saldo deixa de valer). Pix online pago e nunca usado é
    devolvido ao comprador pelo PSP; nos outros casos a devolução é com a loja."""
    if v.status == "cancelado":
        raise ErroApi("vale_cancelado", "Este vale já foi cancelado.", 409)
    devolvido_psp = False
    if v.status == "ativo" and v.psp not in (None, "estatico") and v.txid and v.saldo == v.valor:
        try:
            await pix.provider_da_loja(loja).estornar(v.txid, v.valor)
            devolvido_psp = True
        except ErroPsp as e:
            raise pix.erro_psp(e) from None
    elif v.status == "pendente" and v.psp not in (None, "estatico") and v.txid:
        try:
            await pix.provider_da_loja(loja).cancelar(v.txid)
        except ErroPsp as e:
            log.warning("vale_cancelar_pix_falhou", extra={"txid": v.txid, "erro": str(e)})
    sobra = v.saldo
    v.status = "cancelado"
    v.saldo = ZERO
    v.cancelado_por = usuario_id
    v.motivo_cancelamento = motivo[:200]
    if sobra > 0:
        db.add(_mov(v, "cancelamento", -sobra, usuario_id=usuario_id))
    registrar(
        db,
        loja.id,
        "vale.cancelado",
        ref_tabela="vale_presente",
        ref_id=v.id,
        usuario_id=usuario_id,
        dados={"saldo": str(sobra), "motivo": motivo, "devolvido_psp": devolvido_psp},
    )
    return v


async def expirar(db: AsyncSession, loja: Loja) -> int:
    """Diário: vale ativo depois da validade passa a "expirado"; Pix de compra
    online que ninguém pagou em 2 dias deixa de valer."""
    dia = hoje(loja)
    n = 0
    for v in await db.scalars(
        select(ValePresente).where(
            ValePresente.loja_id == loja.id,
            ValePresente.status == "ativo",
            ValePresente.validade < dia,
        )
    ):
        v.status = "expirado"
        n += 1
    limite = datetime.now(UTC) - timedelta(days=2)
    for v in await db.scalars(
        select(ValePresente).where(
            ValePresente.loja_id == loja.id,
            ValePresente.status == "pendente",
            ValePresente.criado_em < limite,
        )
    ):
        v.status = "cancelado"
        v.motivo_cancelamento = "Pix não pago"
        n += 1
    return n


async def por_token(db: AsyncSession, token: str) -> tuple[ValePresente, Loja]:
    if not 16 <= len(token) <= 64:
        raise ErroApi("nao_encontrado", "Vale não encontrado.", 404)
    linha = (
        await db.execute(
            select(ValePresente, Loja)
            .join(Loja, Loja.id == ValePresente.loja_id)
            .where(ValePresente.token == token)
        )
    ).first()
    if linha is None:
        raise ErroApi("nao_encontrado", "Vale não encontrado.", 404)
    return linha[0], linha[1]
