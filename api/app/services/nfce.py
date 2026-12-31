"""NFC-e: monta a nota da conta fechada e emite pelo adaptador da loja.

Configuração em `loja.config["fiscal"]`:
- ativo, provedor ("fake" | "apinotas"), ambiente ("homologacao" | "producao"),
  serie, emitir_auto (emitir sozinho ao fechar a conta);
- padrões tributários do Simples (ncm, cfop, csosn) usados quando o
  produto não tem os seus (`produto.fiscal`);
- ApiNotas: url, caminhos e o token (cifrado com Fernet).

Ao fechar a conta, `enfileirar` cria a nota "pendente" na mesma transação;
o worker (`processar_pendentes`) emite em segundo plano e tenta de novo
quando o emissor está fora do ar. O caixa também pode emitir na hora.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.erros import ErroApi
from app.models import (
    DocumentoFiscal,
    Loja,
    Pagamento,
    Pedido,
    PedidoItem,
    Produto,
    Sessao,
)
from app.schemas.comum import arredondar
from app.services.cifra import decifrar
from app.services.eventos import registrar
from app.services.fiscal.apinotas import ApiNotasFiscal
from app.services.fiscal.base import ErroFiscal, FiscalAdapter, ResultadoFiscal
from app.services.fiscal.fake import FakeFiscal

log = logging.getLogger("app.nfce")

ZERO = Decimal("0.00")
MAX_TENTATIVAS = 8

PADRAO: dict[str, Any] = {
    "ativo": False,
    "provedor": "fake",
    "ambiente": "homologacao",
    "serie": 1,
    "emitir_auto": True,
    "ncm": "21069090",
    "cfop": "5102",
    "csosn": "102",
    "url": "",
    "caminhos": {},
    "token": "",
}

# Meio de pagamento da NFC-e (tPag).
TPAG = {
    "dinheiro": "01",
    "credito": "03",
    "debito": "04",
    "voucher": "10",
    "pix_online": "17",
    "cartao_online": "03",
    "pix_balcao": "17",
    "ifood": "99",
    "app_delivery": "99",
    "vale_presente": "05",  # crédito loja
    "fiado": "05",
    "outro": "99",
}

ATIVAS = ("pendente", "autorizada")


def config_fiscal(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("fiscal") or {})}


def ativo(loja: Loja) -> bool:
    return bool(config_fiscal(loja)["ativo"])


def adaptador(loja: Loja) -> FiscalAdapter:
    cfg = config_fiscal(loja)
    if cfg["provedor"] == "apinotas":
        s = get_settings()
        try:
            token = decifrar(cfg.get("token")).get("token", "") if cfg.get("token") else ""
        except ErroApi:
            token = ""
        return ApiNotasFiscal(
            cfg.get("url") or s.apinotas_url,
            token or s.apinotas_token,
            cfg.get("caminhos") or {},
        )
    return FakeFiscal()


async def _itens(db: AsyncSession, sessao: Sessao) -> list[tuple[PedidoItem, Produto | None]]:
    linhas = await db.execute(
        select(PedidoItem, Produto)
        .join(
            Pedido,
            (Pedido.loja_id == PedidoItem.loja_id) & (Pedido.id == PedidoItem.pedido_id),
        )
        .outerjoin(
            Produto,
            (Produto.loja_id == PedidoItem.loja_id) & (Produto.id == PedidoItem.produto_id),
        )
        .where(
            PedidoItem.loja_id == sessao.loja_id,
            Pedido.sessao_id == sessao.id,
            Pedido.status != "cancelado",
            PedidoItem.status == "normal",
            # Cortesia não é venda: fica fora da nota (item a zero é recusado).
            PedidoItem.cortesia_valor.is_(None),
        )
        .order_by(Pedido.criado_em, PedidoItem.criado_em)
    )
    return [(i, p) for i, p in linhas]


async def montar_dados(db: AsyncSession, loja: Loja, sessao: Sessao) -> dict[str, Any]:
    """Dados da nota em formato neutro (o adaptador converte se precisar)."""
    cfg = config_fiscal(loja)
    itens = []
    for n, (item, produto) in enumerate(await _itens(db, sessao), start=1):
        fiscal = (produto.fiscal if produto else None) or {}
        qtd = item.quantidade
        itens.append(
            {
                "numero": n,
                "codigo": (produto.codigo if produto and produto.codigo else None)
                or str(item.produto_id or item.id)[:8],
                "descricao": item.nome_snapshot,
                "ncm": fiscal.get("ncm") or cfg["ncm"],
                "cfop": fiscal.get("cfop") or cfg["cfop"],
                "csosn": fiscal.get("csosn") or cfg["csosn"],
                "cest": fiscal.get("cest") or None,
                "unidade": "KG" if item.unidade == "kg" else "UN",
                "quantidade": str(qtd.normalize()),
                "valor_unitario": str(arredondar(item.total / qtd) if qtd else item.total),
                "valor_total": str(item.total),
            }
        )
    if sessao.rodizio_id and sessao.rodizio_valor > 0:
        # Rodízio entra como um item (preço por pessoa × pessoas).
        pessoas = (sessao.rodizio_adultos or 0) + (sessao.rodizio_criancas or 0)
        itens.append(
            {
                "numero": len(itens) + 1,
                "codigo": "RODIZIO",
                "descricao": "Rodízio",
                "ncm": cfg["ncm"],
                "cfop": cfg["cfop"],
                "csosn": cfg["csosn"],
                "cest": None,
                "unidade": "UN",
                "quantidade": str(pessoas or 1),
                "valor_unitario": str(arredondar(sessao.rodizio_valor / (pessoas or 1))),
                "valor_total": str(sessao.rodizio_valor),
            }
        )
    pagamentos = list(
        await db.scalars(
            select(Pagamento).where(
                Pagamento.loja_id == loja.id,
                Pagamento.sessao_id == sessao.id,
                Pagamento.status == "pago",
            )
        )
    )
    desconto = sessao.desconto + sessao.cupom_desconto + sessao.cashback_usado
    return {
        "ambiente": cfg["ambiente"],
        "serie": int(cfg["serie"]),
        "referencia": str(sessao.id),
        "emitente": {"cnpj": loja.cnpj or "", "nome": loja.nome},
        "itens": itens,
        "valor_itens": str(sessao.subtotal + (sessao.rodizio_valor or 0)),
        "desconto": str(arredondar(desconto)),
        # Taxa de serviço, entrega, couvert e consumação mínima entram como
        # "outras despesas".
        "outras_despesas": str(
            arredondar(
                sessao.taxa_servico
                + sessao.taxa_entrega
                + sessao.couvert
                + sessao.consumacao_complemento
            )
        ),
        "total": str(sessao.total),
        "pagamentos": [
            {
                "forma": TPAG.get(p.metodo, "99"),
                "metodo": p.metodo,
                "valor": str(p.valor),
                "troco": str(p.troco),
            }
            for p in pagamentos
        ],
    }


async def nota_da_sessao(
    db: AsyncSession, loja_id: uuid.UUID, sessao_id: uuid.UUID
) -> DocumentoFiscal | None:
    return await db.scalar(
        select(DocumentoFiscal)
        .where(DocumentoFiscal.loja_id == loja_id, DocumentoFiscal.sessao_id == sessao_id)
        .order_by(DocumentoFiscal.criado_em.desc())
        .limit(1)
    )


async def enfileirar(
    db: AsyncSession, loja: Loja, sessao: Sessao, *, forcar: bool = False
) -> DocumentoFiscal | None:
    """Cria a nota pendente (uma por conta, salvo se a anterior falhou)."""
    cfg = config_fiscal(loja)
    if not cfg["ativo"] or (not cfg["emitir_auto"] and not forcar) or sessao.total <= 0:
        return None
    atual = await nota_da_sessao(db, loja.id, sessao.id)
    if atual is not None and atual.status in ATIVAS:
        return atual
    doc = DocumentoFiscal(
        loja_id=loja.id,
        sessao_id=sessao.id,
        provedor=cfg["provedor"],
        ambiente=cfg["ambiente"],
        status="pendente",
        valor=sessao.total,
    )
    db.add(doc)
    await db.flush()
    return doc


async def desistir_da_sessao(db: AsyncSession, loja: Loja, sessao: Sessao) -> None:
    """Conta reaberta: a nota que ainda não foi enviada sai da fila. Se já foi
    (ou pode ter ido) ao emissor, a conta não reabre."""
    doc = await db.scalar(
        select(DocumentoFiscal)
        .where(
            DocumentoFiscal.loja_id == loja.id,
            DocumentoFiscal.sessao_id == sessao.id,
            DocumentoFiscal.status.in_(ATIVAS),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if doc is None:
        return
    if doc.status == "autorizada" or doc.tentativas > 0:
        raise ErroApi(
            "nota_emitida",
            "A NFC-e desta conta já foi enviada. Cancele a nota em Fiscal antes de reabrir.",
            409,
        )
    await db.delete(doc)


def _aplicar(doc: DocumentoFiscal, r: ResultadoFiscal) -> None:
    doc.externo_id = r.externo_id or doc.externo_id
    for campo in ("numero", "serie", "chave", "protocolo", "url_danfe"):
        valor = getattr(r, campo)
        if valor is not None:
            setattr(doc, campo, valor)
    doc.mensagem = (r.mensagem or "")[:500] or None
    if r.bruto:
        doc.resposta = r.bruto


async def emitir(db: AsyncSession, loja: Loja, doc: DocumentoFiscal) -> DocumentoFiscal:
    """Uma tentativa de emissão (ou consulta, se ficou em processamento)."""
    agora = datetime.now(UTC)
    doc.tentativas += 1
    try:
        ad = adaptador(loja)
        if doc.externo_id and doc.status == "pendente":
            r = await ad.consultar(doc.externo_id)
        else:
            sessao = await db.scalar(
                select(Sessao).where(Sessao.loja_id == loja.id, Sessao.id == doc.sessao_id)
            )
            if sessao is None:
                raise ErroApi("nao_encontrado", "Conta não encontrada.", 404)
            r = await ad.emitir(str(doc.sessao_id), await montar_dados(db, loja, sessao))
    except ErroFiscal as e:
        doc.mensagem = str(e)[:500]
        if doc.tentativas >= MAX_TENTATIVAS:
            doc.status = "erro"
            doc.proxima_tentativa_em = None
        else:
            # 1, 2, 4, 8... minutos.
            doc.proxima_tentativa_em = agora + timedelta(minutes=2 ** (doc.tentativas - 1))
        log.warning("nfce_falhou", extra={"loja_id": str(loja.id), "erro": str(e)})
        return doc
    _aplicar(doc, r)
    if r.status == "processando":
        doc.proxima_tentativa_em = agora + timedelta(seconds=30)
        if doc.tentativas >= MAX_TENTATIVAS * 3:
            doc.status = "erro"
        return doc
    doc.status = r.status if r.status in ("autorizada", "rejeitada") else "rejeitada"
    doc.proxima_tentativa_em = None
    if doc.status == "autorizada":
        doc.emitido_em = agora
    registrar(
        db,
        loja.id,
        f"nfce.{doc.status}",
        ref_tabela="documento_fiscal",
        ref_id=doc.id,
        dados={"sessao_id": str(doc.sessao_id), "mensagem": doc.mensagem},
    )
    return doc


async def processar_pendentes(db: AsyncSession, loja: Loja, limite: int = 20) -> int:
    """Worker: emite as notas pendentes cuja vez chegou. Commita a cada nota."""
    agora = datetime.now(UTC)
    docs = list(
        await db.scalars(
            select(DocumentoFiscal)
            .where(
                DocumentoFiscal.loja_id == loja.id,
                DocumentoFiscal.status == "pendente",
                (DocumentoFiscal.proxima_tentativa_em.is_(None))
                | (DocumentoFiscal.proxima_tentativa_em <= agora),
            )
            .order_by(DocumentoFiscal.criado_em)
            .limit(limite)
            .with_for_update(skip_locked=True)
        )
    )
    for doc in docs:
        await emitir(db, loja, doc)
        await db.commit()
    return len(docs)


async def cancelar(
    db: AsyncSession, loja: Loja, doc: DocumentoFiscal, motivo: str, usuario_id: uuid.UUID
) -> DocumentoFiscal:
    if doc.status != "autorizada" or not doc.externo_id:
        raise ErroApi("nao_cancelavel", "Só dá para cancelar uma nota autorizada.", 409)
    try:
        r = await adaptador(loja).cancelar(doc.externo_id, motivo)
    except ErroFiscal as e:
        raise ErroApi("emissor_indisponivel", str(e), 502) from e
    if r.status != "cancelada":
        raise ErroApi(
            "cancelamento_recusado", r.mensagem or "O emissor recusou o cancelamento.", 422
        )
    doc.status = "cancelada"
    doc.cancelado_em = datetime.now(UTC)
    doc.mensagem = (r.mensagem or motivo)[:500]
    registrar(
        db,
        loja.id,
        "nfce.cancelada",
        ref_tabela="documento_fiscal",
        ref_id=doc.id,
        usuario_id=usuario_id,
        dados={"motivo": motivo},
    )
    return doc


def nota_saida(doc: DocumentoFiscal | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    return {
        "id": str(doc.id),
        "sessao_id": str(doc.sessao_id),
        "status": doc.status,
        "provedor": doc.provedor,
        "ambiente": doc.ambiente,
        "valor": str(doc.valor),
        "numero": doc.numero,
        "serie": doc.serie,
        "chave": doc.chave,
        "protocolo": doc.protocolo,
        "url_danfe": doc.url_danfe,
        "mensagem": doc.mensagem,
        "tentativas": doc.tentativas,
        "criado_em": doc.criado_em.isoformat() if doc.criado_em else None,
        "emitido_em": doc.emitido_em.isoformat() if doc.emitido_em else None,
        "cancelado_em": doc.cancelado_em.isoformat() if doc.cancelado_em else None,
    }
