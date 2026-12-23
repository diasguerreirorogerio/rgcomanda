"""Criação de pedidos (regras 6.2).

- Preço e total sempre recalculados aqui a partir do cardápio vigente; o
  navegador manda só ids e quantidades.
- Produto indisponível, categoria oculta ou fora do horário e adicionais
  inválidos geram um erro por item (`detalhes.itens`).
- `Idempotency-Key`: a mesma chave devolve o pedido já criado.
- Confirmação do primeiro pedido (config) e itens que não passam pela cozinha
  (setor `nenhum`).
"""

import hashlib
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import (
    Categoria,
    ContadorPedido,
    GrupoAdicional,
    Loja,
    OpcaoAdicional,
    Pedido,
    PedidoItem,
    PontoAtendimento,
    Produto,
    ProdutoGrupoAdicional,
    Sessao,
)
from app.schemas.comum import arredondar
from app.schemas.pedido import (
    PedidoEntrada,
    PedidoSaida,
    SessaoSaida,
    item_saida,
)
from app.services import combos, estoque, limites, rodizio
from app.services.cardapio import dentro_do_horario
from app.services.chamados import tipos_abertos
from app.services.eventos import publicar, registrar
from app.services.online import conferir_troco, formas_antecipadas, validar_entrega
from app.services.promocoes import preco_com_promocao, promocoes_ativas
from app.services.sessao import config_da_loja, recalcular_sessao, sessao_para_pedido

UM = Decimal("1")


@dataclass
class _ItemValidado:
    produto: Produto
    quantidade: Decimal
    adicionais: list[dict[str, Any]]
    preco_unitario: Decimal
    total: Decimal
    observacao: str | None
    preco_original: Decimal | None = None
    promocao: str | None = None
    componentes: list[dict[str, Any]] = field(default_factory=list)
    extras: Decimal = Decimal("0")
    rodizio: bool = False


def hash_dispositivo(ip: str | None, user_agent: str | None) -> str:
    """Identifica o aparelho sem guardar IP nem user-agent em claro."""
    base = f"{get_settings().jwt_secret}|{ip or ''}|{user_agent or ''}"
    return hashlib.sha256(base.encode()).hexdigest()


def validar_idempotency_key(chave: str | None) -> str:
    chave = (chave or "").strip()
    if not 8 <= len(chave) <= 100 or not chave.isascii() or not chave.isprintable():
        raise ErroApi(
            "idempotency_key_obrigatoria",
            "Envie o header Idempotency-Key (8 a 100 caracteres) para não duplicar o pedido.",
            400,
        )
    return chave


async def _validar_itens(
    db: AsyncSession,
    loja: Loja,
    entrada: PedidoEntrada,
    agora_utc: datetime,
    servir_em: datetime,
    do_cliente: bool = False,
) -> list[_ItemValidado]:
    produto_ids = {i.produto_id for i in entrada.itens}
    produtos = {
        p.id: (p, c)
        for p, c in (
            await db.execute(
                select(Produto, Categoria)
                .join(
                    Categoria,
                    and_(
                        Categoria.id == Produto.categoria_id, Categoria.loja_id == Produto.loja_id
                    ),
                )
                .where(Produto.loja_id == loja.id, Produto.id.in_(produto_ids))
            )
        ).all()
    }
    vinculos: dict[uuid.UUID, list[GrupoAdicional]] = defaultdict(list)
    for v, g in (
        await db.execute(
            select(ProdutoGrupoAdicional, GrupoAdicional)
            .join(
                GrupoAdicional,
                and_(
                    GrupoAdicional.id == ProdutoGrupoAdicional.grupo_id,
                    GrupoAdicional.loja_id == ProdutoGrupoAdicional.loja_id,
                ),
            )
            .where(
                ProdutoGrupoAdicional.loja_id == loja.id,
                ProdutoGrupoAdicional.produto_id.in_(produto_ids),
            )
            .order_by(ProdutoGrupoAdicional.ordem)
        )
    ).all():
        vinculos[v.produto_id].append(g)
    opcao_ids = {o for i in entrada.itens for o in i.opcoes}
    opcoes = {
        o.id: o
        for o in await db.scalars(
            select(OpcaoAdicional).where(
                OpcaoAdicional.loja_id == loja.id, OpcaoAdicional.id.in_(opcao_ids)
            )
        )
    }

    servir_loja = servir_em.astimezone(ZoneInfo(loja.fuso))
    promos = await promocoes_ativas(db, loja.id)
    partes_combo = await combos.componentes(db, loja.id, produto_ids)
    validados: list[_ItemValidado] = []
    erros: list[dict[str, Any]] = []

    def erro(indice: int, produto_id: uuid.UUID, codigo: str, mensagem: str) -> None:
        erros.append(
            {"indice": indice, "produto_id": str(produto_id), "erro": codigo, "mensagem": mensagem}
        )

    for indice, item in enumerate(entrada.itens):
        par = produtos.get(item.produto_id)
        if par is None:
            erro(
                indice,
                item.produto_id,
                "produto_inexistente",
                "Este produto não está mais no cardápio.",
            )
            continue
        produto, categoria = par
        if not categoria.ativo or (do_cliente and produto.so_equipe):
            erro(indice, produto.id, "produto_indisponivel", f"{produto.nome} não está disponível.")
            continue
        if not produto.disponivel:
            erro(indice, produto.id, "produto_indisponivel", f"{produto.nome} está esgotado.")
            continue
        if not dentro_do_horario(categoria.horario_disponivel, servir_loja):
            h = categoria.horario_disponivel or {}
            erro(
                indice,
                produto.id,
                "fora_do_horario",
                f"{produto.nome} só é servido das {h.get('inicio')} às {h.get('fim')}.",
            )
            continue
        partes = partes_combo.get(produto.id, [])
        acabou = [p.nome for p, _ in partes if not p.disponivel]
        if acabou:
            erro(
                indice,
                produto.id,
                "produto_indisponivel",
                f"{produto.nome}: acabou {', '.join(acabou).lower()}.",
            )
            continue
        if produto.unidade == "un" and item.quantidade != item.quantidade.to_integral_value():
            erro(
                indice, produto.id, "quantidade_invalida", f"{produto.nome} é vendido por unidade."
            )
            continue
        if produto.unidade == "un" and item.quantidade > 99:
            erro(indice, produto.id, "quantidade_invalida", "Máximo de 99 unidades por item.")
            continue

        # Adicionais: cada opção precisa pertencer a um grupo ligado ao produto.
        grupos = {g.id: g for g in vinculos.get(produto.id, [])}
        escolhidas: dict[uuid.UUID, list[OpcaoAdicional]] = defaultdict(list)
        problema = None
        if len(set(item.opcoes)) != len(item.opcoes):
            problema = "Opção repetida."
        for oid in item.opcoes:
            o = opcoes.get(oid)
            if o is None or o.grupo_id not in grupos:
                problema = "Uma das opções escolhidas não vale para este produto."
                break
            if not o.disponivel:
                problema = f"A opção {o.nome} está esgotada."
                break
            escolhidas[o.grupo_id].append(o)
        if problema is None:
            for g in grupos.values():
                n = len(escolhidas.get(g.id, []))
                if n < g.min_escolhas or n > g.max_escolhas:
                    if g.min_escolhas == g.max_escolhas:
                        regra = f"escolha {g.min_escolhas}"
                    elif g.min_escolhas == 0:
                        regra = f"escolha até {g.max_escolhas}"
                    else:
                        regra = f"escolha de {g.min_escolhas} a {g.max_escolhas}"
                    problema = f"{g.nome}: {regra}."
                    break
        if problema is not None:
            erro(indice, produto.id, "adicionais_invalidos", f"{produto.nome}: {problema}")
            continue

        adicionais = [
            {
                "grupo": grupos[gid].nome,
                "opcao_id": str(o.id),
                "nome": o.nome,
                "preco_extra": str(o.preco_extra),
            }
            for gid in grupos  # na ordem dos grupos do produto
            for o in escolhidas.get(gid, [])
        ]
        extras = sum((o.preco_extra for lista in escolhidas.values() for o in lista), Decimal("0"))
        preco, promocao = preco_com_promocao(
            promos, str(produto.id), str(categoria.id), produto.preco, agora_utc, loja.fuso
        )
        unitario = preco + extras
        validados.append(
            _ItemValidado(
                produto=produto,
                quantidade=item.quantidade,
                adicionais=adicionais,
                preco_unitario=preco,
                total=arredondar(unitario * item.quantidade),
                observacao=item.observacao,
                preco_original=produto.preco if promocao else None,
                promocao=promocao,
                componentes=combos.snapshot(partes),
                extras=extras,
            )
        )

    if erros:
        raise ErroApi(
            "itens_invalidos",
            "Alguns itens do pedido precisam de ajuste.",
            409,
            {"itens": erros},
        )
    return validados


def _conferir_maximo(loja: Loja, itens: list[_ItemValidado]) -> None:
    """Máximo de unidades do mesmo produto num pedido do cliente: evita engano e
    trote. A equipe não tem limite. Produto por quilo fica de fora."""
    maximo = int(config_da_loja(loja).get("max_unidades_pedido") or 0)
    if not maximo:
        return
    somas: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0"))
    for i in itens:
        if i.produto.unidade == "un":
            somas[i.produto.id] += i.quantidade
    erros = [
        {
            "indice": n,
            "produto_id": str(i.produto.id),
            "erro": "acima_do_maximo",
            "mensagem": f"{i.produto.nome}: até {maximo} por pedido. "
            "Para pedir mais, fale com a loja.",
        }
        for n, i in enumerate(itens)
        if somas[i.produto.id] > maximo
    ]
    if erros:
        raise ErroApi(
            "itens_invalidos",
            "Alguns itens do pedido precisam de ajuste.",
            409,
            {"itens": erros},
        )


def _linhas_estoque(itens: list[_ItemValidado], novos: list[PedidoItem]) -> list[estoque.Linha]:
    """Uma linha por item e, no combo, uma por parte (com a quantidade multiplicada)."""
    linhas = []
    for n, (i, pi) in enumerate(zip(itens, novos, strict=True)):
        linhas.append(
            estoque.Linha(
                indice=n,
                item_id=pi.id,
                produto_id=i.produto.id,
                opcao_ids=[uuid.UUID(a["opcao_id"]) for a in i.adicionais],
                quantidade=i.quantidade,
                nome=i.produto.nome,
            )
        )
        for c in i.componentes:
            linhas.append(
                estoque.Linha(
                    indice=n,
                    item_id=pi.id,
                    produto_id=uuid.UUID(c["produto_id"]),
                    opcao_ids=[],
                    quantidade=i.quantidade * Decimal(c["quantidade"]),
                    nome=i.produto.nome,
                )
            )
    return linhas


async def _conferir_limites(
    db: AsyncSession, loja: Loja, itens: list[_ItemValidado], dia: date
) -> None:
    """Quantidade limitada por dia. Chamar depois de `_proximo_numero`: o contador
    do dia fica travado até o commit, então dois pedidos não levam a última unidade."""
    pedidas: dict[uuid.UUID, Decimal] = defaultdict(lambda: Decimal("0"))
    primeiro: dict[uuid.UUID, int] = {}
    for n, i in enumerate(itens):
        pedidas[i.produto.id] += i.quantidade
        primeiro.setdefault(i.produto.id, n)
        for c in i.componentes:
            pid = uuid.UUID(c["produto_id"])
            pedidas[pid] += i.quantidade * Decimal(c["quantidade"])
            primeiro.setdefault(pid, n)
    limitados = {
        pid: (nome, limite)
        for pid, nome, limite in await db.execute(
            select(Produto.id, Produto.nome, Produto.limite_dia).where(
                Produto.loja_id == loja.id,
                Produto.id.in_(pedidas),
                Produto.limite_dia.is_not(None),
            )
        )
    }
    if not limitados:
        return
    feitos = await limites.vendidos(db, loja.id, dia, set(limitados))
    erros = []
    for pid, (nome, limite) in limitados.items():
        restam = max(Decimal("0"), Decimal(limite) - feitos[pid])
        if pedidas[pid] <= restam:
            continue
        n = primeiro[pid]
        sobra = limites.texto(restam).replace(".", ",")
        erros.append(
            {
                "indice": n,
                "produto_id": str(itens[n].produto.id),
                "erro": "limite_do_dia",
                "mensagem": f"{nome}: acabou por hoje."
                if restam <= 0
                else f"{nome}: hoje só dá para pedir mais {sobra}.",
            }
        )
    if erros:
        raise ErroApi(
            "itens_invalidos",
            "Alguns itens do pedido precisam de ajuste.",
            409,
            {"itens": sorted(erros, key=lambda e: e["indice"])},
        )


async def _proximo_numero(db: AsyncSession, loja: Loja, agora_utc: datetime):  # type: ignore[no-untyped-def]
    """Número sequencial por loja e dia (no fuso da loja), atômico."""
    data_ref = agora_utc.astimezone(ZoneInfo(loja.fuso)).date()
    stmt = (
        insert(ContadorPedido)
        .values(loja_id=loja.id, data_ref=data_ref, ultimo=1)
        .on_conflict_do_update(
            index_elements=["loja_id", "data_ref"],
            set_={"ultimo": ContadorPedido.ultimo + 1},
        )
        .returning(ContadorPedido.ultimo)
    )
    return data_ref, (await db.execute(stmt)).scalar_one()


def liberar(
    pedido: Pedido, loja: Loja, setores: list[str], agora: datetime, *, agendado: bool = False
) -> None:
    """Status de um pedido que vai para a produção.

    Sem nada a preparar (ex.: bebida em lata) ele pula a cozinha: fica
    "pronto" para o salão levar, ou já "entregue" se a loja ligou
    `sem_preparo_ja_entregue` (balcão em que o item sai na hora). Pedido
    agendado não fica pronto antes da hora: espera como recebido."""
    if not agendado and setores and all(s == "nenhum" for s in setores):
        if config_da_loja(loja).get("sem_preparo_ja_entregue"):
            pedido.status = "entregue"
            pedido.pronto_em = pedido.entregue_em = agora
        else:
            pedido.status = "pronto"
            pedido.pronto_em = agora
    else:
        pedido.status = "recebido"


async def _status_inicial(
    db: AsyncSession,
    loja: Loja,
    sessao: Sessao,
    origem: str,
    itens: list[_ItemValidado],
    tipo_ponto: str = "mesa",
) -> str:
    from app.services.pix import pix_ativo

    cfg = config_da_loja(loja)
    if tipo_ponto == "online" and origem == "online":
        # Online: com Pix obrigatório, só vai para a cozinha depois de pago;
        # pagando na retirada/entrega, espera o aceite da loja.
        if any(formas_antecipadas(loja).values()):
            return "aguardando_pagamento"
        return "aguardando_confirmacao"
    if origem == "qr" and cfg.get("exigir_pagamento_antecipado") and pix_ativo(loja):
        # Só vai para a cozinha depois do Pix pago (seção 6.2). O Pix pago já
        # basta contra pedido falso: não pede também a confirmação.
        return "aguardando_pagamento"
    if origem == "qr" and cfg.get("exigir_confirmacao_primeiro_pedido"):
        # Até o atendente aceitar um pedido da sessão, os pedidos pelo QR aguardam.
        ja_confirmada = await db.scalar(
            select(Pedido.id)
            .where(
                Pedido.loja_id == loja.id,
                Pedido.sessao_id == sessao.id,
                Pedido.status.not_in(
                    ("aguardando_confirmacao", "aguardando_pagamento", "cancelado")
                ),
            )
            .limit(1)
        )
        if ja_confirmada is None:
            return "aguardando_confirmacao"
    return "recebido"  # `liberar` decide entre recebido, pronto e entregue


async def pedido_por_chave(db: AsyncSession, loja_id: uuid.UUID, chave: str) -> Pedido | None:
    return await db.scalar(
        select(Pedido).where(Pedido.loja_id == loja_id, Pedido.idempotency_key == chave)
    )


def _aplicar_rodizio(itens: list[_ItemValidado], categorias: set[str]) -> None:
    """Mesa no rodízio: itens das categorias incluídas saem a R$ 0 (só os
    adicionais são cobrados)."""
    for i in itens:
        if str(i.produto.categoria_id) in categorias:
            i.rodizio = True
            i.preco_unitario = Decimal("0.00")
            i.preco_original = None
            i.promocao = None
            i.total = arredondar(i.extras * i.quantidade)


async def criar_pedido(
    db: AsyncSession,
    *,
    loja: Loja,
    ponto: PontoAtendimento,
    entrada: PedidoEntrada,
    origem: str,
    idempotency_key: str,
    criado_por: uuid.UUID | None = None,
    dispositivo_hash: str | None = None,
    agora_utc: datetime | None = None,
    sessao: Sessao | None = None,
) -> tuple[Pedido, Sessao, bool]:
    """Devolve (pedido, sessão, criado). `criado=False` quando a chave já existia.
    `db` deve estar restrita à loja (RLS)."""
    agora_utc = agora_utc or datetime.now(UTC)

    existente = await pedido_por_chave(db, loja.id, idempotency_key)
    if existente is not None:
        return await _devolver_existente(db, existente, ponto)

    do_cliente = origem in ("qr", "online")
    marcado = entrada.entrega.agendado_para if entrada.entrega else None
    # Item com horário (ex.: café da manhã): vale a hora marcada, não a de agora.
    servir_em = marcado if ponto.tipo == "online" and marcado else agora_utc
    itens = await _validar_itens(db, loja, entrada, agora_utc, servir_em, do_cliente)
    if do_cliente:
        _conferir_maximo(loja, itens)
    entrega, taxa_entrega = None, None
    if ponto.tipo == "online" and origem == "online":
        entrega, taxa_entrega = validar_entrega(
            loja, entrada.entrega, sum((i.total for i in itens), Decimal("0.00"))
        )
    sessao = await sessao_para_pedido(db, ponto, sessao)
    if sessao.rodizio_id:
        _aplicar_rodizio(itens, await rodizio.categorias_incluidas(db, loja.id, sessao.rodizio_id))
    if entrega is not None:
        sessao.entrega = entrega
        sessao.taxa_entrega = taxa_entrega
        sessao.nome_cliente = entrega["nome"]
    if criado_por is not None and ponto.tipo == "mesa" and sessao.garcom_id is None:
        # Quem lança primeiro na mesa passa a ser o garçom dela (gorjeta).
        sessao.garcom_id = criado_por
    data_ref, numero = await _proximo_numero(db, loja, agora_utc)
    await _conferir_limites(db, loja, itens, data_ref)
    pedido = Pedido(
        loja_id=loja.id,
        sessao_id=sessao.id,
        data_ref=data_ref,
        numero=numero,
        origem=origem,
        status=await _status_inicial(db, loja, sessao, origem, itens, ponto.tipo),
        observacao=entrada.observacao,
        nome_cliente=entrada.nome_cliente,
        total=sum((i.total for i in itens), Decimal("0.00")),
        idempotency_key=idempotency_key,
        criado_por=criado_por,
        dispositivo_hash=dispositivo_hash,
    )
    db.add(pedido)
    try:
        await db.flush()
    except IntegrityError:
        # Duas requisições com a mesma chave ao mesmo tempo: a outra venceu.
        # O rollback desfaz também o contador (sem buraco na numeração) e
        # expira os objetos carregados: recarrega loja e ponto.
        await db.rollback()
        await db.refresh(loja)
        await db.refresh(ponto)
        existente = await pedido_por_chave(db, loja.id, idempotency_key)
        if existente is None:
            raise
        return await _devolver_existente(db, existente, ponto)

    novos = [
        PedidoItem(
            loja_id=loja.id,
            pedido_id=pedido.id,
            produto_id=i.produto.id,
            nome_snapshot=i.produto.nome,
            quantidade=i.quantidade,
            unidade=i.produto.unidade,
            preco_unitario_snapshot=i.preco_unitario,
            adicionais_snapshot=i.adicionais,
            total=i.total,
            observacao=i.observacao,
            setor_preparo=i.produto.setor_preparo,
            preco_original=i.preco_original,
            promocao=i.promocao,
            componentes=i.componentes,
            rodizio=i.rodizio,
        )
        for i in itens
    ]
    db.add_all(novos)
    await db.flush()
    baixa = await estoque.baixar(
        db,
        loja.id,
        _linhas_estoque(itens, novos),
    )
    if entrada.nome_cliente and not sessao.nome_cliente:
        sessao.nome_cliente = entrada.nome_cliente
    if entrada.cupom:
        from app.services.promocoes import cupom_valido, vincular

        soma = (sessao.subtotal or Decimal("0.00")) + sum((i.total for i in itens), Decimal("0.00"))
        vincular(sessao, await cupom_valido(db, loja, entrada.cupom, soma, sessao))
    if pedido.status == "recebido":
        liberar(pedido, loja, [i.produto.setor_preparo for i in itens], agora_utc)
    sessao.ultimo_movimento_em = agora_utc
    sessao.alerta_inatividade_em = None
    await recalcular_sessao(db, sessao, loja, ponto.tipo)
    if entrega is not None:
        conferir_troco(entrega, sessao.total)
    registrar(
        db,
        loja.id,
        "pedido.criado",
        ref_tabela="pedido",
        ref_id=pedido.id,
        usuario_id=criado_por,
        dados={
            "numero": numero,
            "origem": origem,
            "status": pedido.status,
            "total": str(pedido.total),
        },
    )
    await db.commit()
    await estoque.avisar(loja.id, baixa)
    await avisar_pedido(pedido, ponto.id, "pedido.criado")
    return pedido, sessao, True


async def avisar_pedido(pedido: Pedido, ponto_id: uuid.UUID, tipo: str) -> None:
    await publicar(
        pedido.loja_id,
        tipo,
        pedido_id=pedido.id,
        sessao_id=pedido.sessao_id,
        ponto_id=ponto_id,
        status=pedido.status,
        numero=pedido.numero,
    )


# --- Status (painel da cozinha) ------------------------------------------------------

# Para onde cada status pode ir pelo painel (inclui voltar um passo, para desfazer
# um toque errado). Entregar é do salão; cancelar entra com o atendente (Fase 6).
TRANSICOES = {
    # O salão pode entregar direto, sem a cozinha passar por "pronto"
    # (pão, café, item de balcão). A cozinha continua sem marcar entregue.
    "recebido": ("em_preparo", "pronto", "entregue"),
    "em_preparo": ("pronto", "recebido", "entregue"),
    "pronto": ("entregue", "em_preparo"),
}
VOLTAS = {("em_preparo", "recebido"), ("pronto", "em_preparo")}
SO_SALAO = {"entregue"}
MARCOS = {"em_preparo": "preparo_em", "pronto": "pronto_em", "entregue": "entregue_em"}


async def mudar_status(
    db: AsyncSession,
    *,
    pedido: Pedido,
    novo: str,
    perfil: str,
    usuario_id: uuid.UUID,
    agora_utc: datetime | None = None,
) -> Pedido:
    agora_utc = agora_utc or datetime.now(UTC)
    if novo == pedido.status:
        return pedido
    if novo not in TRANSICOES.get(pedido.status, ()):
        raise ErroApi(
            "transicao_invalida",
            f"Não dá para mudar o pedido de “{pedido.status}” para “{novo}”.",
            409,
            {"status_atual": pedido.status},
        )
    if novo in SO_SALAO and perfil == "cozinha":
        raise ErroApi("sem_permissao", "Quem marca como entregue é o salão.", 403)
    anterior = pedido.status
    pedido.status = novo
    if (anterior, novo) in VOLTAS:
        # Desfaz o marco do passo desfeito; o anterior continua valendo.
        setattr(pedido, MARCOS[anterior], None)
    elif novo in MARCOS:
        setattr(pedido, MARCOS[novo], agora_utc)
    registrar(
        db,
        pedido.loja_id,
        "pedido.status",
        ref_tabela="pedido",
        ref_id=pedido.id,
        usuario_id=usuario_id,
        dados={"de": anterior, "para": novo},
    )
    ponto_id = await db.scalar(
        select(Sessao.ponto_id).where(
            Sessao.loja_id == pedido.loja_id, Sessao.id == pedido.sessao_id
        )
    )
    if novo == "pronto":
        from app.services.whatsapp import avisar_pronto

        await avisar_pronto(db, pedido)
        from app.services.ifood import marcar_pronto

        await marcar_pronto(db, pedido)
        from app.services import delivery_apps

        await delivery_apps.marcar_pronto(db, pedido)
    await db.commit()
    await avisar_pedido(pedido, ponto_id, "pedido.atualizado")
    if novo in ("entregue", "cancelado"):
        from app.models import Loja
        from app.services.caixa import fechar_se_paga

        loja = await db.get(Loja, pedido.loja_id)
        if loja is not None:
            await fechar_se_paga(db, loja, pedido.sessao_id)
    return pedido


async def _devolver_existente(
    db: AsyncSession, pedido: Pedido, ponto: PontoAtendimento
) -> tuple[Pedido, Sessao, bool]:
    sessao = await db.scalar(
        select(Sessao).where(Sessao.loja_id == pedido.loja_id, Sessao.id == pedido.sessao_id)
    )
    if sessao is None or sessao.ponto_id != ponto.id:
        raise ErroApi(
            "idempotency_key_em_uso",
            "Esta chave de pedido já foi usada em outro ponto de atendimento.",
            409,
        )
    return pedido, sessao, False


# --- Leitura ------------------------------------------------------------------------


async def pedidos_da_sessao(db: AsyncSession, sessao: Sessao) -> list[PedidoSaida]:
    pedidos = list(
        await db.scalars(
            select(Pedido)
            .where(Pedido.loja_id == sessao.loja_id, Pedido.sessao_id == sessao.id)
            .order_by(Pedido.criado_em, Pedido.numero)
        )
    )
    itens: dict[uuid.UUID, list[PedidoItem]] = defaultdict(list)
    if pedidos:
        for item in await db.scalars(
            select(PedidoItem)
            .where(
                PedidoItem.loja_id == sessao.loja_id,
                PedidoItem.pedido_id.in_([p.id for p in pedidos]),
            )
            .order_by(PedidoItem.criado_em)
        ):
            itens[item.pedido_id].append(item)
    return [pedido_saida(p, itens.get(p.id, [])) for p in pedidos]


def pedido_saida(pedido: Pedido, itens: list[PedidoItem]) -> PedidoSaida:
    return PedidoSaida(
        id=pedido.id,
        numero=pedido.numero,
        status=pedido.status,
        origem=pedido.origem,
        total=pedido.total,
        observacao=pedido.observacao,
        nome_cliente=pedido.nome_cliente,
        urgente=pedido.urgente,
        criado_em=pedido.criado_em,
        itens=[item_saida(i) for i in itens],
    )


async def _fidelidade(db: AsyncSession, sessao: Sessao) -> dict[str, Any] | None:
    if not sessao.cliente_fidelidade_id:
        return None
    from app.services import fidelidade

    loja = await db.get(Loja, sessao.loja_id)
    return await fidelidade.resumo(db, loja, sessao) if loja else None


async def sessao_saida(db: AsyncSession, sessao: Sessao, com_pedidos: bool = True) -> SessaoSaida:
    return SessaoSaida(
        id=sessao.id,
        status=sessao.status,
        nome_cliente=sessao.nome_cliente,
        subtotal=sessao.subtotal,
        taxa_servico=sessao.taxa_servico,
        desconto=sessao.desconto,
        total=sessao.total,
        total_pago=sessao.total_pago,
        cobrar_taxa=sessao.cobrar_taxa is not False,
        taxa_entrega=sessao.taxa_entrega,
        couvert=sessao.couvert,
        cobrar_couvert=sessao.cobrar_couvert is not False,
        consumacao_complemento=sessao.consumacao_complemento,
        rodizio=await rodizio.resumo_da_sessao(db, sessao),
        entrega=sessao.entrega,
        cashback_usado=sessao.cashback_usado,
        cupom_codigo=sessao.cupom_codigo,
        cupom_desconto=sessao.cupom_desconto,
        fidelidade=await _fidelidade(db, sessao),
        pedidos=await pedidos_da_sessao(db, sessao) if com_pedidos else [],
        chamados=await tipos_abertos(db, sessao),
    )
