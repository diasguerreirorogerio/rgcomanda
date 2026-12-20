"""Pedidos do Rappi, 99Food e aiqfome direto no painel da cozinha, no mesmo
molde da integração com o iFood (`services/ifood.py`).

O worker busca os pedidos novos de cada app ligado a cada 30 segundos. Pedido
novo vira um pedido do RG Comanda no ponto do app ("Rappi", "99Food",
"aiqfome"): vai para a cozinha, aparece no painel de senhas e entra nos
relatórios com a origem do app. O valor é pago no app, então o pagamento entra
como "App de delivery (pago no app)" e não passa pela gaveta.

Itens: o produto do cardápio é achado pelo código interno (o código externo no
app) ou pelo nome; sem produto, o item entra só com o nome do app (vai para a
cozinha, sem baixa de estoque). O preço é o do app.

Ações devolvidas ao app pelo worker (`acao_pendente`): confirmar (com a
confirmação automática ligada) e pronto (quando a cozinha marca pronto).

Os contratos das APIs reais estão em `mensageria/delivery.py` e não foram
testados com conta real: cada normalizador abaixo lê o formato SUPOSTO do app.
"""

import logging
import secrets
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, Pagamento, Pedido, PedidoApp, PedidoItem, PontoAtendimento, Produto
from app.schemas.comum import arredondar
from app.services import estoque
from app.services.cifra import decifrar
from app.services.eventos import registrar
from app.services.mensageria.delivery import (
    AdaptadorDelivery,
    ApiDelivery,
    ErroDelivery,
    FakeDelivery,
)
from app.services.qrcodes import gerar_qr_token

log = logging.getLogger(__name__)

APPS: dict[str, str] = {"rappi": "Rappi", "99food": "99Food", "aiqfome": "aiqfome"}
PADRAO: dict[str, Any] = {
    "provedor": "desligado",  # desligado | fake | api
    "loja_externa": "",
    "client_id": "",
    "client_secret": "",  # cifrado
    "confirmar_auto": True,
}
MAX_TENTATIVAS_ACAO = 10


def _exigir_app(app: str) -> None:
    if app not in APPS:
        raise ErroApi("app_desconhecido", "App de delivery desconhecido.", 404)


def config_app(loja: Loja, app: str) -> dict[str, Any]:
    _exigir_app(app)
    todos = (loja.config or {}).get("delivery_apps") or {}
    return {**PADRAO, **(todos.get(app) or {})}


def apps_ativos(loja: Loja) -> list[str]:
    return [a for a in APPS if config_app(loja, a)["provedor"] != "desligado"]


def algum_ativo(loja: Loja) -> bool:
    return bool(apps_ativos(loja))


def adaptador(loja: Loja, app: str) -> AdaptadorDelivery:
    cfg = config_app(loja, app)
    if cfg["provedor"] == "api":
        segredo = ""
        if cfg.get("client_secret"):
            try:
                segredo = decifrar(cfg["client_secret"]).get("segredo", "")
            except ErroApi:
                segredo = ""
        return ApiDelivery(app, cfg["loja_externa"], cfg["client_id"], segredo)
    return FakeDelivery(app, str(loja.id))


async def garantir_ponto(db: AsyncSession, loja: Loja, app: str) -> PontoAtendimento:
    nome = APPS[app]
    ponto = await db.scalar(
        select(PontoAtendimento)
        .where(
            PontoAtendimento.loja_id == loja.id,
            PontoAtendimento.tipo == "delivery",
            PontoAtendimento.identificador == nome,
        )
        .limit(1)
    )
    if ponto is None:
        ponto = PontoAtendimento(
            loja_id=loja.id, tipo="delivery", identificador=nome, qr_token=gerar_qr_token()
        )
        db.add(ponto)
        await db.flush()
    return ponto


# --- Normalização ---------------------------------------------------------------------


def _dec(v: Any) -> Decimal:
    try:
        return arredondar(Decimal(str(v or 0)))
    except ArithmeticError:
        return Decimal("0.00")


def _qtd(v: Any) -> Decimal:
    try:
        q = Decimal(str(v or 1))
    except ArithmeticError:
        q = Decimal("1")
    return q if q > 0 else Decimal("1")


def _item(codigo: Any, nome: Any, qtd: Any, unit: Any, total: Any, obs: Any, opcoes: list) -> dict:
    return {
        "codigo": str(codigo or "").strip(),
        "nome": str(nome or "Item")[:120],
        "quantidade": _qtd(qtd),
        "preco_unitario": _dec(unit),
        "total": _dec(total) if total not in (None, "") else None,
        "observacao": (str(obs)[:200] if obs else None),
        "opcoes": opcoes,
    }


def normalizar(app: str, dados: dict[str, Any]) -> dict[str, Any]:
    """Converte o pedido do formato (suposto) de cada app para um formato único."""
    if app == "rappi":
        o = dados.get("order_detail") or dados
        cliente = dados.get("customer") or o.get("customer") or {}
        end = o.get("delivery_information") or {}
        totais = o.get("totals") or {}
        itens = [
            _item(
                i.get("sku"),
                i.get("name"),
                i.get("quantity"),
                i.get("unit_price_without_discount") or i.get("price"),
                i.get("total"),
                i.get("comments"),
                [
                    {
                        "nome": s.get("name"),
                        "quantidade": s.get("quantity", 1),
                        "preco": _dec(s.get("unit_price") or s.get("price")),
                    }
                    for s in (i.get("subitems") or [])
                ],
            )
            for i in (o.get("items") or [])
        ]
        nome = " ".join(str(x) for x in (cliente.get("first_name"), cliente.get("last_name")) if x)
        return {
            "id": str(o.get("order_id") or dados.get("id")),
            "codigo": str(o.get("order_id") or "")[-6:] or None,
            "modalidade": "retirada"
            if str(o.get("delivery_method") or "").lower() == "pickup"
            else "entrega",
            "cliente": {"nome": nome, "telefone": cliente.get("phone_number")},
            "endereco": {
                "endereco": end.get("complete_address"),
                "complemento": end.get("complement"),
                "bairro": end.get("neighborhood"),
                "referencia": end.get("reference"),
            },
            "itens": itens,
            "taxa_entrega": _dec((totais.get("charges") or {}).get("shipping")),
            "desconto": _dec(totais.get("total_discounts")),
            "total": _dec(totais.get("total_order")),
        }
    if app == "99food":
        cliente = dados.get("customer") or {}
        end = dados.get("address") or {}
        preco = dados.get("price") or {}
        rua = " ".join(str(x) for x in (end.get("street"), end.get("number")) if x)
        return {
            "id": str(dados.get("order_id") or dados.get("id")),
            "codigo": str(dados.get("short_code") or "")[:20] or None,
            "modalidade": "retirada"
            if str(dados.get("delivery_type") or "").lower() in ("pickup", "takeout")
            else "entrega",
            "cliente": {"nome": cliente.get("name"), "telefone": cliente.get("phone")},
            "endereco": {
                "endereco": rua,
                "complemento": end.get("complement"),
                "bairro": end.get("district"),
                "referencia": end.get("reference"),
            },
            "itens": [
                _item(
                    i.get("external_code") or i.get("sku_id"),
                    i.get("name"),
                    i.get("amount") or i.get("quantity"),
                    i.get("price"),
                    i.get("total_price"),
                    i.get("remark"),
                    [
                        {
                            "nome": op.get("name"),
                            "quantidade": op.get("amount", 1),
                            "preco": _dec(op.get("price")),
                        }
                        for op in (i.get("options") or [])
                    ],
                )
                for i in (dados.get("items") or [])
            ],
            "taxa_entrega": _dec(preco.get("delivery_fee")),
            "desconto": _dec(preco.get("discount")),
            "total": _dec(preco.get("total")),
        }
    # aiqfome
    cliente = dados.get("customer") or {}
    end = dados.get("address") or {}
    rua = " ".join(str(x) for x in (end.get("street"), end.get("number")) if x)
    return {
        "id": str(dados.get("id")),
        "codigo": str(dados.get("display_id") or "")[:20] or None,
        "modalidade": "retirada"
        if str(dados.get("delivery_type") or "").lower() in ("pickup", "takeout")
        else "entrega",
        "cliente": {"nome": cliente.get("name"), "telefone": cliente.get("phone")},
        "endereco": {
            "endereco": rua,
            "complemento": end.get("complement"),
            "bairro": end.get("neighborhood"),
            "referencia": end.get("reference"),
        },
        "itens": [
            _item(
                i.get("external_code"),
                i.get("name"),
                i.get("quantity"),
                i.get("unit_price"),
                i.get("total"),
                i.get("observation"),
                [
                    {
                        "nome": op.get("name"),
                        "quantidade": op.get("quantity", 1),
                        "preco": _dec(op.get("price")),
                    }
                    for op in (i.get("options") or [])
                ],
            )
            for i in (dados.get("items") or [])
        ],
        "taxa_entrega": _dec(dados.get("delivery_fee")),
        "desconto": _dec(dados.get("discount")),
        "total": _dec(dados.get("total")),
    }


# --- Registro -------------------------------------------------------------------------


async def _produtos(db: AsyncSession, loja_id: uuid.UUID) -> tuple[dict, dict]:
    por_codigo: dict[str, Produto] = {}
    por_nome: dict[str, Produto] = {}
    for p in await db.scalars(select(Produto).where(Produto.loja_id == loja_id)):
        if p.codigo:
            por_codigo[p.codigo.strip().lower()] = p
        por_nome.setdefault(p.nome.strip().lower(), p)
    return por_codigo, por_nome


async def registrar_pedido(
    db: AsyncSession, loja: Loja, app: str, bruto: dict[str, Any], agora: datetime | None = None
) -> PedidoApp:
    """Cria o pedido do RG Comanda para um pedido novo do app (idempotente)."""
    from app.services.caixa import recalcular_pago
    from app.services.pedido import _proximo_numero, avisar_pedido, liberar
    from app.services.sessao import recalcular_sessao, sessao_para_pedido

    agora = agora or datetime.now(UTC)
    dados = normalizar(app, bruto)
    externo_id = dados["id"]
    if not externo_id or externo_id == "None":
        raise ErroDelivery("Pedido do app sem identificador.")
    existente = await db.scalar(
        select(PedidoApp).where(
            PedidoApp.loja_id == loja.id,
            PedidoApp.app == app,
            PedidoApp.externo_id == externo_id,
        )
    )
    if existente is not None:
        return existente

    nome_app = APPS[app]
    ponto = await garantir_ponto(db, loja, app)
    sessao = await sessao_para_pedido(db, ponto)
    cliente = dados["cliente"]
    entrega: dict[str, Any] = {
        "modalidade": dados["modalidade"],
        "nome": (cliente.get("nome") or f"Cliente {nome_app}")[:80],
        "telefone": None,  # os apps mascaram o telefone do cliente
        "app": nome_app,
        "codigo_app": dados["codigo"],
    }
    if dados["modalidade"] == "entrega":
        end = dados["endereco"]
        entrega |= {
            "endereco": (end.get("endereco") or "")[:200],
            "complemento": end.get("complemento") or None,
            "bairro": (end.get("bairro") or "")[:80],
            "referencia": end.get("referencia") or None,
        }
    sessao.entrega = entrega
    sessao.nome_cliente = entrega["nome"]
    sessao.taxa_entrega = dados["taxa_entrega"]
    sessao.desconto = dados["desconto"]

    por_codigo, por_nome = await _produtos(db, loja.id)
    data_ref, numero = await _proximo_numero(db, loja, agora)
    rotulo = f"{nome_app} #{dados['codigo'] or externo_id[:8]}"
    pedido = Pedido(
        loja_id=loja.id,
        sessao_id=sessao.id,
        data_ref=data_ref,
        numero=numero,
        origem=app,
        status="recebido",
        observacao=rotulo[:300],
        total=Decimal("0.00"),
        idempotency_key=f"{app}:{externo_id}"[:100],
    )
    db.add(pedido)
    await db.flush()

    itens: list[PedidoItem] = []
    linhas: list[estoque.Linha] = []
    for n, it in enumerate(dados["itens"]):
        codigo = it["codigo"].lower()
        produto = por_codigo.get(codigo) if codigo else None
        produto = produto or por_nome.get(it["nome"].strip().lower())
        adicionais = [
            {
                "grupo": "Opções",
                "nome": f"{op.get('quantidade', 1)}x {op.get('nome')}"[:80],
                "preco_extra": str(op.get("preco") or Decimal("0.00")),
            }
            for op in it["opcoes"]
        ]
        extras = sum((Decimal(a["preco_extra"]) for a in adicionais), Decimal("0"))
        total = (
            it["total"]
            if it["total"] is not None
            else arredondar((it["preco_unitario"] + extras) * it["quantidade"])
        )
        item = PedidoItem(
            loja_id=loja.id,
            pedido_id=pedido.id,
            produto_id=produto.id if produto else None,
            nome_snapshot=it["nome"],
            quantidade=it["quantidade"],
            unidade=produto.unidade if produto else "un",
            preco_unitario_snapshot=it["preco_unitario"],
            adicionais_snapshot=adicionais,
            total=total,
            observacao=it["observacao"],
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
                    quantidade=it["quantidade"],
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
        # O pedido já foi aceito no app: entra mesmo sem insumo (o caixa vê o saldo).
        log.warning("delivery_sem_estoque", extra={"loja_id": str(loja.id), "app": app})

    await recalcular_sessao(db, sessao, loja, "delivery")
    if sessao.total > 0:
        db.add(
            Pagamento(
                loja_id=loja.id,
                sessao_id=sessao.id,
                metodo="app_delivery",
                valor=sessao.total,
                status="pago",
                descricao=rotulo[:200],
            )
        )
        await db.flush()
    await recalcular_pago(db, sessao)

    cfg = config_app(loja, app)
    registro = PedidoApp(
        loja_id=loja.id,
        app=app,
        externo_id=externo_id[:64],
        codigo_exibicao=(dados["codigo"] or "")[:20] or None,
        pedido_id=pedido.id,
        status_app="novo",
        acao_pendente="confirmar" if cfg["confirmar_auto"] else None,
        dados={
            "total_app": str(dados["total"]),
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
        dados={"numero": numero, "origem": app, "codigo": registro.codigo_exibicao},
    )
    await db.commit()
    await estoque.avisar(loja.id, baixa)
    await avisar_pedido(pedido, ponto.id, "pedido.criado")
    return registro


async def marcar_pronto(db: AsyncSession, pedido: Pedido) -> None:
    """Chamado quando a cozinha marca pronto (antes do commit de quem chama)."""
    if pedido.origem not in APPS:
        return
    registro = await db.scalar(
        select(PedidoApp).where(
            PedidoApp.loja_id == pedido.loja_id, PedidoApp.pedido_id == pedido.id
        )
    )
    if registro is not None and registro.status_app != "cancelado":
        registro.acao_pendente = "pronto"
        registro.erro = None


async def processar(db: AsyncSession, loja: Loja) -> int:
    """Uma rodada em cada app ligado: pedidos novos e ações pendentes."""
    novos = 0
    for app in apps_ativos(loja):
        try:
            ad = adaptador(loja, app)
            pedidos = await ad.pedidos_novos()
        except ErroDelivery as exc:
            log.warning(
                "delivery_falhou", extra={"loja_id": str(loja.id), "app": app, "erro": str(exc)}
            )
            continue
        for bruto in pedidos:
            try:
                await registrar_pedido(db, loja, app, bruto)
                novos += 1
            except (ErroDelivery, KeyError, TypeError, ValueError) as exc:
                await db.rollback()
                log.warning(
                    "delivery_pedido_falhou",
                    extra={"loja_id": str(loja.id), "app": app, "erro": str(exc)},
                )
        pendentes = list(
            await db.scalars(
                select(PedidoApp).where(
                    PedidoApp.loja_id == loja.id,
                    PedidoApp.app == app,
                    PedidoApp.acao_pendente.is_not(None),
                )
            )
        )
        for registro in pendentes:
            acao = registro.acao_pendente
            tentativas = int((registro.dados or {}).get("tentativas", 0))
            try:
                await ad.acao(registro.externo_id, acao)  # type: ignore[arg-type]
                registro.acao_pendente = None
                registro.erro = None
                registro.status_app = {"confirmar": "confirmado", "pronto": "pronto"}.get(
                    acao or "", registro.status_app
                )
                registro.dados = {**(registro.dados or {}), "tentativas": 0}
            except ErroDelivery as exc:
                tentativas += 1
                registro.erro = str(exc)[:300]
                registro.dados = {**(registro.dados or {}), "tentativas": tentativas}
                if tentativas >= MAX_TENTATIVAS_ACAO:
                    registro.acao_pendente = None
            await db.commit()
    return novos


def saida(r: PedidoApp, numero: int | None = None, status: str | None = None) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "app": r.app,
        "app_nome": APPS.get(r.app, r.app),
        "externo_id": r.externo_id,
        "codigo": r.codigo_exibicao,
        "pedido_id": str(r.pedido_id) if r.pedido_id else None,
        "numero": numero,
        "status": status,
        "status_app": r.status_app,
        "acao_pendente": r.acao_pendente,
        "erro": r.erro,
        "sem_cadastro": (r.dados or {}).get("sem_cadastro") or [],
        "criado_em": r.criado_em.isoformat(),
    }


async def recentes(
    db: AsyncSession, loja_id: uuid.UUID, app: str | None = None, limite: int = 50
) -> list[dict[str, Any]]:
    q = (
        select(PedidoApp, Pedido.numero, Pedido.status)
        .outerjoin(
            Pedido,
            (Pedido.id == PedidoApp.pedido_id) & (Pedido.loja_id == PedidoApp.loja_id),
        )
        .where(PedidoApp.loja_id == loja_id)
    )
    if app:
        q = q.where(PedidoApp.app == app)
    linhas = (await db.execute(q.order_by(PedidoApp.criado_em.desc()).limit(limite))).all()
    return [saida(r, n, s) for r, n, s in linhas]


def exemplo(app: str, produtos: list[Produto], modalidade: str) -> dict[str, Any]:
    """Pedido de teste no formato (suposto) do app, com produtos do cardápio."""
    codigo = f"{secrets.randbelow(9000) + 1000}"
    entrega = modalidade == "entrega"
    sub = sum((p.preco for p in produtos), Decimal("0"))
    taxa = Decimal("6.00") if entrega else Decimal("0.00")
    if app == "rappi":
        return {
            "order_detail": {
                "order_id": f"RP{codigo}{secrets.randbelow(99999):05d}",
                "delivery_method": "delivery" if entrega else "pickup",
                "items": [
                    {
                        "sku": p.codigo or "",
                        "name": p.nome,
                        "quantity": 1,
                        "unit_price_without_discount": float(p.preco),
                        "comments": None,
                        "subitems": [],
                    }
                    for p in produtos
                ],
                "totals": {
                    "charges": {"shipping": float(taxa)},
                    "total_discounts": 0,
                    "total_order": float(sub + taxa),
                },
                "delivery_information": {
                    "complete_address": "Rua de Teste, 100",
                    "neighborhood": "Centro",
                },
            },
            "customer": {"first_name": "Cliente", "last_name": "Rappi"},
        }
    if app == "99food":
        return {
            "order_id": f"99{codigo}{secrets.randbelow(99999):05d}",
            "short_code": codigo,
            "delivery_type": "delivery" if entrega else "pickup",
            "customer": {"name": "Cliente 99Food"},
            "address": {"street": "Rua de Teste", "number": "100", "district": "Centro"},
            "items": [
                {
                    "external_code": p.codigo or "",
                    "name": p.nome,
                    "amount": 1,
                    "price": float(p.preco),
                    "total_price": float(p.preco),
                }
                for p in produtos
            ],
            "price": {"delivery_fee": float(taxa), "discount": 0, "total": float(sub + taxa)},
        }
    return {
        "id": f"AQ{codigo}{secrets.randbelow(99999):05d}",
        "display_id": codigo,
        "delivery_type": "delivery" if entrega else "pickup",
        "customer": {"name": "Cliente aiqfome"},
        "address": {"street": "Rua de Teste", "number": "100", "neighborhood": "Centro"},
        "items": [
            {
                "external_code": p.codigo or "",
                "name": p.nome,
                "quantity": 1,
                "unit_price": float(p.preco),
                "total": float(p.preco),
            }
            for p in produtos
        ],
        "delivery_fee": float(taxa),
        "discount": 0,
        "total": float(sub + taxa),
    }
