"""Pedido online: retirada no balcão ou entrega (delivery).

Cada loja tem um ponto de atendimento do tipo "online" (criado ao ligar o
pedido online). O cliente abre `/p/<slug>`, monta o pedido, escolhe retirar
ou receber em casa e informa nome, telefone e, na entrega, o endereço. A taxa
de entrega vem da tabela de bairros da loja, nunca do navegador.
"""

import re
import unicodedata
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import Loja, PontoAtendimento
from app.services import agendamento
from app.services.qrcodes import gerar_qr_token

PADRAO: dict[str, Any] = {
    "ativo": False,
    "retirada": True,
    "entrega": False,
    "bairros": [],  # [{"nome": "Centro", "taxa": "5.00"}]
    "pedido_minimo": "0.00",
    "tempo_retirada_min": 20,
    "tempo_entrega_min": 50,
    # "pix": paga ao pedir (Pix e, se ligado, cartão online); "na_entrega":
    # paga na retirada/entrega (o pedido espera o aceite da loja).
    "pagamento": "pix",
    # Aceitar cartão online ao pedir (precisa do cartão configurado na loja).
    "cartao": False,
    # Cliente escolhe dia e hora (de 30 em 30 min), até N dias à frente (0 = só hoje).
    "agendamento": False,
    "agendamento_dias": 2,
}

IDENTIFICADOR = "Pedido online"


def config_online(loja: Loja) -> dict[str, Any]:
    cfg = dict((loja.config or {}).get("online") or {})
    return {**PADRAO, **cfg}


def _chave(nome: str) -> str:
    sem_acento = unicodedata.normalize("NFD", nome).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


def publico(loja: Loja) -> dict[str, Any]:
    """O que o cliente precisa saber para montar o pedido."""
    c = config_online(loja)
    return {
        "retirada": bool(c["retirada"]),
        "entrega": bool(c["entrega"]),
        "bairros": [{"nome": b["nome"], "taxa": str(b["taxa"])} for b in c["bairros"]],
        "pedido_minimo": str(c["pedido_minimo"]),
        "tempo_retirada_min": c["tempo_retirada_min"],
        "tempo_entrega_min": c["tempo_entrega_min"],
        "pagamento": c["pagamento"],
        "agendamento": bool(c["agendamento"]),
        **formas_antecipadas(loja),
    }


def formas_antecipadas(loja: Loja) -> dict[str, bool]:
    """Como o cliente pode pagar ao pedir: Pix e/ou cartão online."""
    from app.services.cartao import cartao_ativo
    from app.services.pix import pix_ativo

    c = config_online(loja)
    antecipado = c["pagamento"] == "pix"
    return {
        "aceita_pix": antecipado and pix_ativo(loja),
        "aceita_cartao": antecipado and bool(c["cartao"]) and cartao_ativo(loja),
    }


def validar_entrega(loja: Loja, entrega: Any, subtotal: Decimal) -> tuple[dict[str, Any], Decimal]:
    """Confere a escolha do cliente e devolve (dados guardados, taxa de entrega)."""
    c = config_online(loja)
    if not c["ativo"]:
        raise ErroApi("online_desligado", "Esta loja não está recebendo pedidos online.", 409)
    if entrega is None:
        raise ErroApi("entrega_obrigatoria", "Escolha retirar no balcão ou receber em casa.", 422)
    if not c.get(entrega.modalidade):
        raise ErroApi(
            "modalidade_indisponivel",
            "Retirada indisponível."
            if entrega.modalidade == "retirada"
            else "A loja não está fazendo entregas.",
            409,
        )
    minimo = Decimal(str(c["pedido_minimo"] or "0"))
    if subtotal < minimo:
        raise ErroApi(
            "pedido_minimo",
            f"O pedido mínimo é de R$ {minimo:.2f}".replace(".", ",") + ".",
            422,
            {"pedido_minimo": str(minimo)},
        )
    dados: dict[str, Any] = {
        "modalidade": entrega.modalidade,
        "nome": entrega.nome,
        "telefone": entrega.telefone,
    }
    taxa = Decimal("0.00")
    if entrega.modalidade == "entrega":
        if not entrega.endereco or not entrega.bairro:
            raise ErroApi("endereco_obrigatorio", "Informe o endereço e o bairro.", 422)
        bairro = next(
            (b for b in c["bairros"] if _chave(b["nome"]) == _chave(entrega.bairro)), None
        )
        if bairro is None:
            raise ErroApi("bairro_fora_da_area", "A loja não entrega nesse bairro.", 422)
        taxa = Decimal(str(bairro["taxa"])).quantize(Decimal("0.01"))
        dados |= {
            "endereco": entrega.endereco,
            "complemento": entrega.complemento,
            "bairro": bairro["nome"],
            "referencia": entrega.referencia,
        }
    if c["pagamento"] == "na_entrega" and entrega.pagar_com:
        dados["pagar_com"] = entrega.pagar_com
        if entrega.pagar_com == "dinheiro" and entrega.troco_para is not None:
            dados["troco_para"] = str(entrega.troco_para.quantize(Decimal("0.01")))
    if entrega.agendado_para is not None:
        dados |= agendamento.validar(loja, entrega.modalidade, entrega.agendado_para)
    return dados, taxa


def conferir_troco(entrega: dict[str, Any], total: Decimal) -> None:
    """Depois do total calculado (com taxa e cupom): a nota precisa cobrir a conta."""
    if entrega.get("troco_para") and Decimal(entrega["troco_para"]) < total:
        raise ErroApi(
            "troco_insuficiente",
            f"O troco precisa ser para um valor de R$ {total:.2f}".replace(".", ",") + " ou mais.",
            422,
            {"total": str(total)},
        )


def pagamento_combinado(entrega: dict[str, Any] | None, pendente: Decimal) -> dict[str, Any]:
    """Como o cliente disse que paga, e quanto de troco levar."""
    dados = entrega or {}
    nota = dados.get("troco_para")
    troco = Decimal(nota) - pendente if nota and pendente > 0 else Decimal("0")
    return {
        "pagar_com": dados.get("pagar_com"),
        "troco_para": nota,
        "troco": str(troco) if troco > 0 else None,
    }


async def garantir_ponto(db: AsyncSession, loja: Loja) -> PontoAtendimento:
    """Ponto "Pedido online" da loja (cria ou reativa)."""
    ponto = await db.scalar(
        select(PontoAtendimento)
        .where(PontoAtendimento.loja_id == loja.id, PontoAtendimento.tipo == "online")
        .order_by(PontoAtendimento.criado_em)
        .limit(1)
    )
    if ponto is None:
        ponto = PontoAtendimento(
            loja_id=loja.id,
            tipo="online",
            identificador=IDENTIFICADOR,
            qr_token=gerar_qr_token(),
        )
        db.add(ponto)
        await db.flush()
    else:
        ponto.ativo = True
    return ponto


def resumo(entrega: dict[str, Any] | None) -> dict[str, Any] | None:
    """Dados de entrega para a equipe (painel, atendente, caixa)."""
    if not entrega:
        return None
    return {k: v for k, v in entrega.items() if v not in (None, "")}
