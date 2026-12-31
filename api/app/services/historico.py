"""Histórico de ações (tabela `evento`) em linguagem de gente, para o dono
saber quem cancelou, estornou, deu desconto ou mudou preço."""

import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Evento, Pagamento, Pedido, PedidoItem, PontoAtendimento, Sessao, Usuario
from app.services.relatorios import Periodo

ROTULOS = {
    "pedido.criado": "Pedido enviado",
    "pedido.status": "Pedido mudou de etapa",
    "pedido.confirmado": "Pedido confirmado",
    "pedido.cancelado": "Pedido cancelado",
    "pedido.urgente": "Pedido marcado como urgente",
    "pedido.sem_urgencia": "Urgência do pedido retirada",
    "item.cancelado": "Item cancelado",
    "item.movido": "Item passado para outra mesa",
    "item.cortesia": "Item de cortesia",
    "item.cortesia_desfeita": "Cortesia desfeita",
    "sessao.aberta": "Conta aberta",
    "sessao.fechada": "Conta fechada",
    "sessao.reaberta": "Conta reaberta",
    "sessao.transferida": "Mesa transferida",
    "sessao.juntada": "Mesas juntadas",
    "sessao.taxa": "Taxa de serviço alterada",
    "sessao.couvert": "Couvert alterado",
    "sessao.desconto": "Desconto na conta",
    "sessao.cupom": "Cupom na conta",
    "sessao.garcom": "Garçom da mesa alterado",
    "chamado.criado": "Cliente chamou",
    "chamado.atendido": "Chamado atendido",
    "turno.aberto": "Caixa aberto",
    "turno.fechado": "Caixa fechado",
    "caixa.sangria": "Sangria",
    "caixa.suprimento": "Suprimento",
    "pagamento.registrado": "Pagamento registrado",
    "pagamento.estornado": "Pagamento estornado",
    "pix.criado": "Pix gerado",
    "pix.pago": "Pix pago",
    "pix.cancelado": "Pix cancelado",
    "cartao.criado": "Cartão online iniciado",
    "cartao.pago": "Cartão online pago",
    "tef.iniciada": "Cobrança na maquininha",
    "tef.cancelada": "Maquininha cancelada",
    "nfce.cancelada": "NFC-e cancelada",
    "produto.preco": "Preço alterado",
    "produto.excluido": "Produto excluído",
    "produto.esgotado": "Produto esgotado",
    "produto.disponivel": "Produto de volta ao cardápio",
    "cardapio.importado": "Cardápio importado",
    "combo.definido": "Combo alterado",
    "promocao.criada": "Promoção criada",
    "promocao.editada": "Promoção alterada",
    "promocao.apagada": "Promoção apagada",
    "cupom.criado": "Cupom criado",
    "cupom.editado": "Cupom alterado",
    "cupom.apagado": "Cupom apagado",
    "loja.recado": "Recado para a equipe",
    "loja.checklist": "Checklist alterado",
    "loja.pausada": "Pedidos do cliente pausados",
    "loja.retomada": "Pedidos do cliente retomados",
    "estoque.compra": "Compra lançada",
    "estoque.nota_importada": "Nota de compra importada",
    "estoque.descarte_lote": "Lote descartado",
    "conta_pagar.criada": "Conta a pagar criada",
    "conta_pagar.paga": "Conta a pagar paga",
    "conta_pagar.cancelada": "Conta a pagar cancelada",
    "conferencia.repasses_importados": "Repasses importados",
    "fidelidade.identificado": "Cliente da fidelidade na conta",
    "fidelidade.resgate": "Cashback usado",
    "fidelidade.resgate_desfeito": "Cashback devolvido",
    "fidelidade.cliente_excluido": "Cliente da fidelidade excluído",
    "vale.criado": "Vale-presente criado",
    "vale.vendido": "Vale-presente vendido",
    "vale.pago": "Vale-presente pago",
    "vale.cancelado": "Vale-presente cancelado",
    "fiado.recebido": "Fiado recebido",
    "fiado.ajuste": "Dívida do fiado ajustada",
    "fiado.limite": "Limite do fiado alterado",
    "fiado.cliente_excluido": "Cliente do fiado excluído",
    "entrega.atribuida": "Entrega passada ao entregador",
    "entrega.acerto": "Acerto com entregador",
    "reserva.criada": "Reserva criada",
    "reserva.atualizada": "Reserva alterada",
    "ponto.ajuste": "Ponto ajustado",
    "ponto.cancelado": "Ponto cancelado",
}

# O que o dono mais quer conferir: dinheiro que saiu ou preço que mudou.
IMPORTANTES = (
    "pedido.cancelado",
    "item.cancelado",
    "item.movido",
    "item.cortesia",
    "item.cortesia_desfeita",
    "sessao.reaberta",
    "sessao.desconto",
    "sessao.taxa",
    "sessao.couvert",
    "pagamento.estornado",
    "caixa.sangria",
    "caixa.suprimento",
    "turno.aberto",
    "turno.fechado",
    "nfce.cancelada",
    "produto.preco",
    "produto.excluido",
    "cardapio.importado",
    "loja.pausada",
    "loja.retomada",
    "loja.recado",
    "vale.cancelado",
    "fiado.ajuste",
    "fiado.limite",
    "conta_pagar.cancelada",
    "ponto.ajuste",
    "ponto.cancelado",
)
GRUPOS: dict[str, tuple[str, ...]] = {
    "pedidos": ("pedido.", "item.", "chamado."),
    "contas": ("sessao.", "fidelidade.", "vale.", "fiado."),
    "caixa": ("turno.", "caixa.", "pagamento.", "pix.", "cartao.", "tef.", "nfce."),
    "cardapio": ("produto.", "cardapio.", "combo.", "promocao.", "cupom.", "loja."),
    "estoque": ("estoque.", "conta_pagar.", "conferencia."),
}
COLUNAS = ["quando", "acao", "onde", "detalhes", "usuario"]
MAX_CSV = 5000

# Só estes campos vão para a tela: nada de telefone, id interno ou txid.
_CAMPOS = (
    ("item", ""),
    ("nome", ""),
    ("produto", ""),
    ("produtos", "produtos"),
    ("tarefas", "tarefas"),
    ("valor", "valor"),
    ("de", "de"),
    ("para", "para"),
    ("total", "total"),
    ("diferenca", "diferença"),
    ("de_mesa", "de"),
    ("para_mesa", "para"),
    ("recado", ""),
    ("motivo", "motivo"),
)
_DINHEIRO = {"valor", "de", "para", "total", "diferenca"}
_SEM_NOME = ("fidelidade.", "reserva.", "fila.", "vale.")


def _reais(v: Any) -> str:
    try:
        d = Decimal(str(v))
    except InvalidOperation:
        return str(v).replace("_", " ")
    texto = f"{abs(d):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"{'-' if d < 0 else ''}R$ {texto}"


def detalhes(tipo: str, dados: dict[str, Any]) -> str:
    if tipo == "sessao.transferida":
        return ""  # só ids internos
    partes = []
    for campo, rotulo in _CAMPOS:
        v = dados.get(campo)
        if v in (None, "") or isinstance(v, (dict, list, bool)):
            continue
        if campo == "nome" and tipo.startswith(_SEM_NOME):
            continue
        texto = _reais(v) if campo in _DINHEIRO else str(v)
        partes.append(f"{rotulo} {texto}".strip())
    if dados.get("minutos"):
        partes.append(f"por {dados['minutos']} min")
    if dados.get("agendado") is True:
        partes.append("mudança agendada")
    if dados.get("so_hoje"):
        partes.append("só hoje")
    return " · ".join(partes)


async def _onde(db: AsyncSession, loja_id: uuid.UUID, eventos: list[Evento]) -> dict:
    """Mesa e número do pedido de cada evento (por `ref_id`)."""
    refs: dict[str, set[uuid.UUID]] = {}
    for e in eventos:
        if e.ref_tabela and e.ref_id:
            refs.setdefault(e.ref_tabela, set()).add(e.ref_id)
    saida: dict[uuid.UUID, str] = {}
    ponto = and_(PontoAtendimento.loja_id == Sessao.loja_id, PontoAtendimento.id == Sessao.ponto_id)
    if ids := refs.get("sessao"):
        for i, nome in await db.execute(
            select(Sessao.id, PontoAtendimento.identificador)
            .join(PontoAtendimento, ponto)
            .where(Sessao.loja_id == loja_id, Sessao.id.in_(ids))
        ):
            saida[i] = nome
    if ids := refs.get("pagamento"):
        for i, nome in await db.execute(
            select(Pagamento.id, PontoAtendimento.identificador)
            .join(
                Sessao, and_(Sessao.loja_id == Pagamento.loja_id, Sessao.id == Pagamento.sessao_id)
            )
            .join(PontoAtendimento, ponto)
            .where(Pagamento.loja_id == loja_id, Pagamento.id.in_(ids))
        ):
            saida[i] = nome
    pedido = (
        select(Pedido.id, Pedido.numero, PontoAtendimento.identificador)
        .join(Sessao, and_(Sessao.loja_id == Pedido.loja_id, Sessao.id == Pedido.sessao_id))
        .join(PontoAtendimento, ponto)
        .where(Pedido.loja_id == loja_id)
    )
    if ids := refs.get("pedido"):
        for i, numero, nome in await db.execute(pedido.where(Pedido.id.in_(ids))):
            saida[i] = f"{nome} · pedido {numero:03d}"
    if ids := refs.get("pedido_item"):
        for _, numero, nome, i in await db.execute(
            pedido.add_columns(PedidoItem.id)
            .join(
                PedidoItem,
                and_(PedidoItem.loja_id == Pedido.loja_id, PedidoItem.pedido_id == Pedido.id),
            )
            .where(PedidoItem.id.in_(ids))
        ):
            saida[i] = f"{nome} · pedido {numero:03d}"
    return saida


async def listar(
    db: AsyncSession,
    loja_id: uuid.UUID,
    p: Periodo,
    *,
    grupo: str,
    usuario_id: uuid.UUID | None,
    limite: int,
    pular: int = 0,
) -> tuple[int, list[dict[str, Any]]]:
    filtro = [Evento.loja_id == loja_id, Evento.criado_em >= p.inicio, Evento.criado_em < p.fim]
    if grupo == "importantes":
        filtro.append(Evento.tipo.in_(IMPORTANTES))
    elif grupo in GRUPOS:
        filtro.append(or_(*(Evento.tipo.startswith(x, autoescape=True) for x in GRUPOS[grupo])))
    if usuario_id is not None:
        filtro.append(Evento.usuario_id == usuario_id)
    total = await db.scalar(select(func.count()).select_from(Evento).where(*filtro))
    linhas = (
        await db.execute(
            select(Evento, Usuario.nome)
            .outerjoin(Usuario, Usuario.id == Evento.usuario_id)
            .where(*filtro)
            .order_by(Evento.criado_em.desc(), Evento.id)
            .limit(limite)
            .offset(pular)
        )
    ).all()
    onde = await _onde(db, loja_id, [e for e, _ in linhas])
    return total, [
        {
            "id": str(e.id),
            "criado_em": e.criado_em.isoformat(),
            "tipo": e.tipo,
            "acao": ROTULOS.get(e.tipo, e.tipo.replace(".", " ").replace("_", " ")),
            "onde": onde.get(e.ref_id) if e.ref_id else None,
            "detalhes": detalhes(e.tipo, e.dados or {}),
            "usuario": nome or ("Usuário removido" if e.usuario_id else "Cliente ou sistema"),
            "importante": e.tipo in IMPORTANTES,
        }
        for e, nome in linhas
    ]


def linhas_csv(itens: list[dict[str, Any]], fuso: str) -> list[dict[str, Any]]:
    tz = ZoneInfo(fuso)
    return [
        {
            **i,
            "quando": datetime.fromisoformat(i["criado_em"])
            .astimezone(tz)
            .strftime("%d/%m/%Y %H:%M:%S"),
        }
        for i in itens
    ]
