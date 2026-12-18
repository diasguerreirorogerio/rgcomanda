"""Cupom de aniversário automático.

O cliente da fidelidade pode informar a data de nascimento. Uma vez por dia o
worker gera, para quem faz aniversário no mês, um cupom pessoal (só vale na
conta desse cliente, uma vez, até o fim do mês) e põe o aviso na fila do
WhatsApp quando a loja tem WhatsApp ligado.
"""

import secrets
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import extract, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ClienteFidelidade, Cupom, Loja, MensagemWhatsapp
from app.services import whatsapp
from app.services.eventos import registrar

TEXTO = (
    "Feliz aniversário, {nome}! A {loja} preparou um presente: use o cupom {cupom} "
    "e ganhe {desconto} até {validade}."
)
PADRAO: dict[str, Any] = {
    "ativo": False,
    "tipo": "percentual",
    "valor": "10.00",
    "pedido_minimo": "0.00",
    "texto": TEXTO,
}
_LETRAS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def config_aniversario(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("aniversario") or {})}


def ativo(loja: Loja) -> bool:
    return bool(config_aniversario(loja)["ativo"])


def _fim_do_mes(hoje: date, fuso: str) -> datetime:
    ano, mes = (hoje.year + 1, 1) if hoje.month == 12 else (hoje.year, hoje.month + 1)
    return datetime.combine(date(ano, mes, 1), time.min, tzinfo=ZoneInfo(fuso)).astimezone(UTC)


def _desconto(cfg: dict[str, Any]) -> str:
    valor = Decimal(str(cfg["valor"]))
    if cfg["tipo"] == "percentual":
        return f"{valor.normalize():f}% de desconto"
    return f"R$ {valor:.2f} de desconto".replace(".", ",")


def _codigo() -> str:
    return "NIVER" + "".join(secrets.choice(_LETRAS) for _ in range(6))


async def gerar(db: AsyncSession, loja: Loja, agora: datetime | None = None) -> int:
    """Cria os cupons do mês que ainda faltam. Pode rodar várias vezes por dia."""
    if not ativo(loja):
        return 0
    cfg = config_aniversario(loja)
    hoje = (agora or datetime.now(UTC)).astimezone(ZoneInfo(loja.fuso)).date()
    ja_tem = select(Cupom.cliente_fidelidade_id).where(
        Cupom.loja_id == loja.id,
        Cupom.aniversario_ano == hoje.year,
        Cupom.cliente_fidelidade_id.is_not(None),
    )
    clientes = list(
        await db.scalars(
            select(ClienteFidelidade).where(
                ClienteFidelidade.loja_id == loja.id,
                ClienteFidelidade.nascimento.is_not(None),
                extract("month", ClienteFidelidade.nascimento) == hoje.month,
                ClienteFidelidade.id.not_in(ja_tem),
            )
        )
    )
    if not clientes:
        return 0
    valido_ate = _fim_do_mes(hoje, loja.fuso)
    ultimo_dia = valido_ate.astimezone(ZoneInfo(loja.fuso)).date().toordinal() - 1
    validade = date.fromordinal(ultimo_dia).strftime("%d/%m")
    avisar = whatsapp.ativo(loja)
    criados = 0
    for c in clientes:
        codigo = _codigo()
        r = await db.execute(
            insert(Cupom)
            .values(
                loja_id=loja.id,
                codigo=codigo,
                descricao=f"Aniversário de {c.nome or whatsapp.numero_whatsapp(c.telefone)}"[:120],
                tipo=cfg["tipo"],
                valor=Decimal(str(cfg["valor"])),
                pedido_minimo=Decimal(str(cfg["pedido_minimo"])),
                valido_ate=valido_ate,
                limite_usos=1,
                usos=0,
                ativo=True,
                cliente_fidelidade_id=c.id,
                aniversario_ano=hoje.year,
            )
            .on_conflict_do_nothing()
            .returning(Cupom.id)
        )
        cupom_id = r.scalar()
        if cupom_id is None:
            continue
        criados += 1
        registrar(
            db,
            loja.id,
            "cupom.aniversario",
            ref_tabela="cupom",
            ref_id=cupom_id,
            dados={"cliente_id": str(c.id)},
        )
        telefone = whatsapp.numero_whatsapp(c.telefone)
        if avisar and len(telefone) >= 12:
            nome = (c.nome or "").split()
            db.add(
                MensagemWhatsapp(
                    loja_id=loja.id,
                    cliente_fidelidade_id=c.id,
                    motivo="aniversario",
                    telefone=telefone,
                    texto=whatsapp.montar_texto(
                        cfg["texto"] or TEXTO,
                        nome=nome[0] if nome else "",
                        loja=loja.nome,
                        cupom=codigo,
                        desconto=_desconto(cfg),
                        validade=validade,
                    ),
                )
            )
    await db.flush()
    return criados
