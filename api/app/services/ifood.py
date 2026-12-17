"""Pedidos do iFood direto no painel da cozinha.

O worker consulta os eventos do iFood a cada 30 segundos (polling, como o
iFood pede). Pedido novo vira um pedido do RG Comanda no ponto "iFood": vai
para a cozinha, aparece no painel de senhas e entra nos relatórios com a
origem "ifood". O valor já foi pago no app (ou será cobrado pelo iFood), então
o pagamento entra como "iFood (pago no app)" e não passa pela gaveta.

Itens: o produto do cardápio é achado pelo código PDV (`externalCode` no
iFood = `codigo` do produto); sem código igual, pelo nome. Sem produto, o
item entra só com o nome do iFood (vai para a cozinha, sem baixa de estoque).
O preço é o do iFood.

Ações devolvidas ao iFood pelo worker (`acao_pendente`): confirmar (quando a
loja liga a confirmação automática) e pronto (quando a cozinha marca pronto).
Cancelamento pelo iFood cancela o pedido aqui e estorna o pagamento.
"""

import logging
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import Loja, Pagamento, Pedido, PedidoIfood, PedidoItem, PontoAtendimento, Produto
from app.schemas.comum import arredondar
from app.services import estoque
from app.services.cifra import decifrar
from app.services.eventos import registrar
from app.services.mensageria.ifood import AdaptadorIfood, ErroIfood, FakeIfood, IfoodApi
from app.services.qrcodes import gerar_qr_token

log = logging.getLogger(__name__)

IDENTIFICADOR = "iFood"
PADRAO: dict[str, Any] = {
    "provedor": "desligado",  # desligado | fake | api
    "merchant_id": "",
    "client_id": "",
    "client_secret": "",  # cifrado
    "confirmar_auto": True,
}
NOVO = {"PLC", "PLACED"}
CANCELADO = {"CAN", "CANCELLED"}
MAX_TENTATIVAS_ACAO = 10


def config_ifood(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("ifood") or {})}


def ativo(loja: Loja) -> bool:
    return config_ifood(loja)["provedor"] != "desligado"


def adaptador(loja: Loja) -> AdaptadorIfood:
    cfg = config_ifood(loja)
    if cfg["provedor"] == "api":
        s = get_settings()
        segredo = ""
        if cfg.get("client_secret"):
            try:
                segredo = decifrar(cfg["client_secret"]).get("segredo", "")
            except ErroApi:
                segredo = ""
        return IfoodApi(
            cfg["merchant_id"],
            cfg.get("client_id") or s.ifood_client_id,
            segredo or s.ifood_client_secret,
        )
    return FakeIfood(str(loja.id))


async def garantir_ponto(db: AsyncSession, loja: Loja) -> PontoAtendimento:
    ponto = await db.scalar(
        select(PontoAtendimento)
        .where(PontoAtendimento.loja_id == loja.id, PontoAtendimento.tipo == "ifood")
        .order_by(PontoAtendimento.criado_em)
        .limit(1)
    )
    if ponto is None:
        ponto = PontoAtendimento(
            loja_id=loja.id, tipo="ifood", identificador=IDENTIFICADOR, qr_token=gerar_qr_token()
        )
        db.add(ponto)
        await db.flush()
    return ponto


def _dec(v: Any) -> Decimal:
    return arredondar(Decimal(str(v or 0)))


def _entrega(dados: dict[str, Any]) -> dict[str, Any]:
    cliente = dados.get("customer") or {}
    fone = cliente.get("phone") or {}
    tipo = (dados.get("orderType") or "DELIVERY").upper()
    saida: dict[str, Any] = {
        "modalidade": "entrega" if tipo == "DELIVERY" else "retirada",
        "nome": (cliente.get("name") or "Cliente iFood")[:80],
        "telefone": None,  # o iFood mascara o telefone; o localizador vai em `observacao`
        "ifood": dados.get("displayId"),
    }
    if fone.get("localizer"):
        saida["localizador"] = str(fone["localizer"])[:20]
    end = ((dados.get("delivery") or {}).get("deliveryAddress")) or {}
    if saida["modalidade"] == "entrega" and end:
        rua = end.get("formattedAddress") or " ".join(
            str(x) for x in (end.get("streetName"), end.get("streetNumber")) if x
        )
        saida |= {
            "endereco": (rua or "")[:200],
            "complemento": (end.get("complement") or None),
            "bairro": (end.get("neighborhood") or "")[:80],
            "referencia": (end.get("reference") or None),
        }
    return saida


async def _produtos(db: AsyncSession, loja_id: uuid.UUID) -> tuple[dict, dict]:
    por_codigo: dict[str, Produto] = {}
    por_nome: dict[str, Produto] = {}
    for p in await db.scalars(select(Produto).where(Produto.loja_id == loja_id)):
        if p.codigo:
            por_codigo[p.codigo.strip().lower()] = p
        por_nome.setdefault(p.nome.strip().lower(), p)
    return por_codigo, por_nome


async def registrar_pedido(
    db: AsyncSession, loja: Loja, dados: dict[str, Any], agora: datetime | None = None
) -> PedidoIfood:
    """Cria o pedido do RG Comanda para um pedido novo do iFood (idempotente)."""
    from app.services.caixa import recalcular_pago
    from app.services.pedido import _proximo_numero, avisar_pedido, liberar
    from app.services.sessao import recalcular_sessao, sessao_para_pedido

    agora = agora or datetime.now(UTC)
    ifood_id = str(dados["id"])
    existente = await db.scalar(
        select(PedidoIfood).where(PedidoIfood.loja_id == loja.id, PedidoIfood.ifood_id == ifood_id)
    )
    if existente is not None:
        return existente

    ponto = await garantir_ponto(db, loja)
    sessao = await sessao_para_pedido(db, ponto)
    entrega = _entrega(dados)
    sessao.entrega = entrega
    sessao.nome_cliente = entrega["nome"]
    total_ifood = dados.get("total") or {}
    sessao.taxa_entrega = _dec(total_ifood.get("deliveryFee")) + _dec(
        total_ifood.get("additionalFees")
    )
    sessao.desconto = _dec(total_ifood.get("benefits"))

    por_codigo, por_nome = await _produtos(db, loja.id)
    data_ref, numero = await _proximo_numero(db, loja, agora)
    pedido = Pedido(
        loja_id=loja.id,
        sessao_id=sessao.id,
        data_ref=data_ref,
        numero=numero,
        origem="ifood",
        status="recebido",
        observacao=(f"iFood #{dados.get('displayId') or ifood_id[:8]}")[:300],
        total=Decimal("0.00"),
        idempotency_key=f"ifood:{ifood_id}"[:100],
    )
    db.add(pedido)
    await db.flush()

    itens: list[PedidoItem] = []
    linhas: list[estoque.Linha] = []
    for n, it in enumerate(dados.get("items") or []):
        codigo = str(it.get("externalCode") or "").strip().lower()
        produto = por_codigo.get(codigo) if codigo else None
        produto = produto or por_nome.get(str(it.get("name") or "").strip().lower())
        qtd = Decimal(str(it.get("quantity") or 1))
        opcoes = it.get("options") or []
        adicionais = [
            {
                "grupo": str(o.get("groupName") or "Opções")[:60],
                "nome": f"{o.get('quantity', 1)}x {o.get('name')}"[:80],
                "preco_extra": str(_dec(o.get("unitPrice"))),
            }
            for o in opcoes
        ]
        unitario = _dec(it.get("unitPrice"))
        total = _dec(it.get("totalPrice")) or arredondar(
            unitario * qtd + sum((_dec(o.get("price")) for o in opcoes), Decimal("0"))
        )
        item = PedidoItem(
            loja_id=loja.id,
            pedido_id=pedido.id,
            produto_id=produto.id if produto else None,
            nome_snapshot=str(it.get("name") or "Item iFood")[:120],
            quantidade=qtd,
            unidade=produto.unidade if produto else "un",
            preco_unitario_snapshot=unitario,
            adicionais_snapshot=adicionais,
            total=total,
            observacao=(it.get("observations") or None) and str(it["observations"])[:200],
            setor_preparo=produto.setor_preparo if produto else "cozinha",
        )
        itens.append(item)
        if produto is not None:
            linhas.append(
                estoque.Linha(
                    indice=n,
                    item_id=None,
                    produto_id=produto.id,
                    opcao_ids=[],
                    quantidade=qtd,
                    nome=produto.nome,
                )
            )
    db.add_all(itens)
    await db.flush()
    for li in linhas:
        li.item_id = itens[li.indice].id
    pedido.total = sum((i.total for i in itens), Decimal("0.00"))
    liberar(pedido, loja, [i.setor_preparo for i in itens], agora)
    if pedido.status == "pronto":
        pedido.pronto_em = agora

    baixa = estoque.Resultado()
    try:
        async with db.begin_nested():
            baixa = await estoque.baixar(db, loja.id, linhas)
    except ErroApi:
        # O pedido já foi aceito no iFood: entra mesmo sem insumo (o caixa vê o saldo).
        log.warning("ifood_sem_estoque", extra={"loja_id": str(loja.id), "pedido": ifood_id})

    await recalcular_sessao(db, sessao, loja, "ifood")
    if sessao.total > 0:
        db.add(
            Pagamento(
                loja_id=loja.id,
                sessao_id=sessao.id,
                metodo="ifood",
                valor=sessao.total,
                status="pago",
                descricao=f"iFood #{dados.get('displayId') or ifood_id[:8]}"[:200],
            )
        )
        await db.flush()
    await recalcular_pago(db, sessao)

    cfg = config_ifood(loja)
    registro = PedidoIfood(
        loja_id=loja.id,
        ifood_id=ifood_id,
        codigo_exibicao=str(dados.get("displayId") or "")[:20] or None,
        pedido_id=pedido.id,
        status_ifood="PLACED",
        acao_pendente="confirmar" if cfg["confirmar_auto"] else None,
        dados={
            "tipo": dados.get("orderType"),
            "total": str(_dec(total_ifood.get("orderAmount"))),
            "sem_cadastro": [i.nome_snapshot for i in itens if i.produto_id is None],
        },
    )
    db.add(registro)
    registrar(
        db,
        loja.id,
        "pedido.criado",
        ref_tabela="pedido",
        ref_id=pedido.id,
        dados={
            "numero": numero,
            "origem": "ifood",
            "ifood": registro.codigo_exibicao,
            "total": str(pedido.total),
        },
    )
    await db.commit()
    await estoque.avisar(loja.id, baixa)
    await avisar_pedido(pedido, ponto.id, "pedido.criado")
    return registro


async def cancelar_pelo_ifood(db: AsyncSession, loja: Loja, registro: PedidoIfood) -> None:
    from app.services.atendimento import cancelar_pedido
    from app.services.caixa import recalcular_pago

    registro.status_ifood = "CANCELLED"
    registro.acao_pendente = None
    pedido = await db.scalar(
        select(Pedido).where(Pedido.loja_id == loja.id, Pedido.id == registro.pedido_id)
    )
    if pedido is None or pedido.status == "cancelado":
        await db.commit()
        return
    try:
        _, sessao = await cancelar_pedido(
            db,
            loja=loja,
            pedido=pedido,
            motivo="Cancelado no iFood",
            usuario_id=None,  # type: ignore[arg-type]
        )
    except ErroApi as exc:
        registro.erro = f"Não deu para cancelar aqui: {exc.mensagem}"[:300]
        await db.commit()
        return
    for pg in await db.scalars(
        select(Pagamento).where(
            Pagamento.loja_id == loja.id,
            Pagamento.sessao_id == sessao.id,
            Pagamento.metodo == "ifood",
            Pagamento.status == "pago",
        )
    ):
        pg.status = "estornado"
    await recalcular_pago(db, sessao)
    if sessao.status in ("aberta", "conta_solicitada"):
        sessao.status = "cancelada"
        sessao.fechada_em = datetime.now(UTC)
    await db.commit()


async def marcar_pronto(db: AsyncSession, pedido: Pedido) -> None:
    """Chamado quando a cozinha marca pronto (antes do commit de quem chama)."""
    if pedido.origem != "ifood":
        return
    registro = await db.scalar(
        select(PedidoIfood).where(
            PedidoIfood.loja_id == pedido.loja_id, PedidoIfood.pedido_id == pedido.id
        )
    )
    if registro is not None and registro.status_ifood != "CANCELLED":
        registro.acao_pendente = "pronto"
        registro.erro = None


async def processar(db: AsyncSession, loja: Loja) -> int:
    """Uma rodada: eventos novos e ações pendentes. Devolve quantos pedidos entraram."""
    ad = adaptador(loja)
    novos = 0
    try:
        eventos = await ad.eventos()
    except ErroIfood as exc:
        log.warning("ifood_eventos_falhou", extra={"loja_id": str(loja.id), "erro": str(exc)})
        eventos = []
    vistos: list[str] = []
    for ev in eventos:
        codigo = str(ev.get("code") or ev.get("fullCode") or "").upper()
        order_id = str(ev.get("orderId") or "")
        try:
            registro = await db.scalar(
                select(PedidoIfood).where(
                    PedidoIfood.loja_id == loja.id, PedidoIfood.ifood_id == order_id
                )
            )
            if codigo in NOVO and registro is None:
                await registrar_pedido(db, loja, await ad.pedido(order_id))
                novos += 1
            elif codigo in CANCELADO and registro is not None:
                await cancelar_pelo_ifood(db, loja, registro)
            elif registro is not None and codigo:
                registro.status_ifood = codigo[:30]
                await db.commit()
            vistos.append(str(ev.get("id")))
        except ErroIfood as exc:
            await db.rollback()
            log.warning("ifood_pedido_falhou", extra={"loja_id": str(loja.id), "erro": str(exc)})
    if vistos:
        try:
            await ad.confirmar_recebimento(vistos)
        except ErroIfood as exc:
            log.warning("ifood_ack_falhou", extra={"loja_id": str(loja.id), "erro": str(exc)})

    pendentes = list(
        await db.scalars(
            select(PedidoIfood).where(
                PedidoIfood.loja_id == loja.id, PedidoIfood.acao_pendente.is_not(None)
            )
        )
    )
    for registro in pendentes:
        acao = registro.acao_pendente
        tentativas = int((registro.dados or {}).get("tentativas", 0))
        try:
            await ad.acao(registro.ifood_id, acao)  # type: ignore[arg-type]
            registro.acao_pendente = None
            registro.erro = None
            registro.status_ifood = {"confirmar": "CONFIRMED", "pronto": "READY_TO_PICKUP"}.get(
                acao, registro.status_ifood
            )
            registro.dados = {**(registro.dados or {}), "tentativas": 0}
        except ErroIfood as exc:
            tentativas += 1
            registro.erro = str(exc)[:300]
            registro.dados = {**(registro.dados or {}), "tentativas": tentativas}
            if tentativas >= MAX_TENTATIVAS_ACAO:
                registro.acao_pendente = None
        await db.commit()
    return novos


def saida(r: PedidoIfood, numero: int | None = None, status: str | None = None) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "ifood_id": r.ifood_id,
        "codigo": r.codigo_exibicao,
        "pedido_id": str(r.pedido_id) if r.pedido_id else None,
        "numero": numero,
        "status": status,
        "status_ifood": r.status_ifood,
        "acao_pendente": r.acao_pendente,
        "erro": r.erro,
        "sem_cadastro": (r.dados or {}).get("sem_cadastro") or [],
        "criado_em": r.criado_em.isoformat(),
    }


async def recentes(db: AsyncSession, loja_id: uuid.UUID, limite: int = 50) -> list[dict[str, Any]]:
    linhas = (
        await db.execute(
            select(PedidoIfood, Pedido.numero, Pedido.status)
            .outerjoin(
                Pedido,
                (Pedido.id == PedidoIfood.pedido_id) & (Pedido.loja_id == PedidoIfood.loja_id),
            )
            .where(PedidoIfood.loja_id == loja_id)
            .order_by(PedidoIfood.criado_em.desc())
            .limit(limite)
        )
    ).all()
    return [saida(r, n, s) for r, n, s in linhas]


async def contar(db: AsyncSession, loja_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count()).select_from(PedidoIfood).where(PedidoIfood.loja_id == loja_id)
        )
        or 0
    )
