"""Importar o XML da NF-e de compra: a entrada de estoque e as contas a pagar
saem da nota do fornecedor.

1. `ler_xml` lê a nota (com ou sem o protocolo `nfeProc`).
2. `previa` acha o fornecedor pelo CNPJ e sugere o insumo de cada item: o
   de-para salvo da última nota daquele fornecedor ou, na falta, o insumo com o
   mesmo nome.
3. `importar` grava: fornecedor (cria se não existir), entrada de cada item
   ligado a um insumo (quantidade × fator de conversão, custo do item com
   frete, desconto, IPI e ST rateados pela própria nota), uma conta a pagar por
   duplicata (ou uma só, com o total da nota) e o de-para para a próxima vez.

A chave de acesso impede importar a mesma nota duas vezes. O XML não é
guardado: só o resumo (`nota_compra`).
"""

import re
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import ContaPagar, Fornecedor, Insumo, ItemFornecedor, Loja, NotaCompra
from app.services import estoque
from app.services.compras import hoje, numero
from app.services.eventos import registrar

NS = "{http://www.portalfiscal.inf.br/nfe}"
MAX_BYTES = 2_000_000
ZERO = Decimal("0.00")


@dataclass
class ItemNota:
    numero: int
    codigo: str
    ean: str | None
    descricao: str
    unidade: str
    quantidade: Decimal
    valor_unitario: Decimal
    # Valor do item com frete, seguro, outras despesas, IPI e ST, menos desconto.
    custo: Decimal


@dataclass
class Duplicata:
    numero: str | None
    vencimento: date
    valor: Decimal


@dataclass
class NotaLida:
    chave: str
    numero: str | None
    serie: str | None
    emitida_em: datetime | None
    emitente_documento: str | None
    emitente_nome: str
    emitente_fantasia: str | None
    emitente_telefone: str | None
    destinatario_documento: str | None
    total: Decimal
    itens: list[ItemNota] = field(default_factory=list)
    duplicatas: list[Duplicata] = field(default_factory=list)


def _erro(msg: str) -> ErroApi:
    return ErroApi("xml_invalido", msg, 422)


def _txt(no: ET.Element | None, caminho: str) -> str | None:
    if no is None:
        return None
    achado = no.find("/".join(f"{NS}{p}" for p in caminho.split("/")))
    if achado is None or achado.text is None:
        return None
    return achado.text.strip() or None


def _dec(no: ET.Element | None, caminho: str, obrigatorio: bool = False) -> Decimal:
    v = _txt(no, caminho)
    if v is None:
        if obrigatorio:
            raise _erro(f"A nota não tem o campo {caminho}.")
        return Decimal("0")
    try:
        return Decimal(v)
    except InvalidOperation as erro:
        raise _erro(f"Valor inválido em {caminho}.") from erro


def _digitos(v: str | None) -> str | None:
    d = re.sub(r"\D", "", v or "")
    return d or None


def _soma_impostos(det: ET.Element) -> Decimal:
    """IPI e ICMS-ST do item (entram no custo de quem compra)."""
    total = Decimal("0")
    imposto = det.find(f"{NS}imposto")
    if imposto is None:
        return total
    for el in imposto.iter():
        if el.tag in (f"{NS}vIPI", f"{NS}vICMSST") and el.text:
            try:
                total += Decimal(el.text.strip())
            except InvalidOperation:
                continue
    return total


def ler_xml(conteudo: str | bytes) -> NotaLida:
    dados = conteudo.encode() if isinstance(conteudo, str) else conteudo
    if len(dados) > MAX_BYTES:
        raise _erro("O arquivo passa de 2 MB. Envie só o XML da nota.")
    # Sem DTD: corta qualquer tentativa de entidade (expansão ou arquivo externo).
    if b"<!DOCTYPE" in dados.upper() or b"<!ENTITY" in dados.upper():
        raise _erro("XML com DOCTYPE não é aceito.")
    try:
        raiz = ET.fromstring(dados)
    except ET.ParseError as erro:
        raise _erro("Não consegui ler o arquivo. Confira se é o XML da NF-e.") from erro
    inf = raiz.find(f".//{NS}infNFe")
    if inf is None:
        raise _erro("O arquivo não é um XML de NF-e (falta infNFe).")
    if _txt(inf, "ide/mod") not in (None, "55"):
        raise _erro("Este XML não é de NF-e modelo 55 (nota de compra).")
    chave = _digitos((inf.get("Id") or "").removeprefix("NFe")) or _digitos(
        _txt(raiz.find(f".//{NS}infProt"), "chNFe")
    )
    if not chave or len(chave) != 44:
        raise _erro("Não achei a chave de acesso (44 números) na nota.")
    emitida = _txt(inf, "ide/dhEmi") or _txt(inf, "ide/dEmi")
    emitida_em = None
    if emitida:
        try:
            emitida_em = datetime.fromisoformat(emitida)
            if emitida_em.tzinfo is None:
                emitida_em = emitida_em.replace(tzinfo=UTC)
        except ValueError:
            emitida_em = None
    emit = inf.find(f"{NS}emit")
    if emit is None:
        raise _erro("A nota não tem emitente.")
    nome = _txt(emit, "xNome")
    if not nome:
        raise _erro("A nota não tem o nome do emitente.")
    dest = inf.find(f"{NS}dest")
    nota = NotaLida(
        chave=chave,
        numero=_txt(inf, "ide/nNF"),
        serie=_txt(inf, "ide/serie"),
        emitida_em=emitida_em,
        emitente_documento=_digitos(_txt(emit, "CNPJ") or _txt(emit, "CPF")),
        emitente_nome=" ".join(nome.split())[:80],
        emitente_fantasia=" ".join((_txt(emit, "xFant") or "").split())[:80] or None,
        emitente_telefone=_digitos(_txt(emit, "enderEmit/fone")),
        destinatario_documento=_digitos(_txt(dest, "CNPJ") or _txt(dest, "CPF")),
        total=_dec(inf, "total/ICMSTot/vNF", obrigatorio=True),
    )
    for det in inf.findall(f"{NS}det"):
        prod = det.find(f"{NS}prod")
        if prod is None:
            continue
        qtd = _dec(prod, "qCom", obrigatorio=True)
        if qtd <= 0:
            raise _erro("Há item com quantidade zero na nota.")
        custo = (
            _dec(prod, "vProd", obrigatorio=True)
            - _dec(prod, "vDesc")
            + _dec(prod, "vFrete")
            + _dec(prod, "vSeg")
            + _dec(prod, "vOutro")
            + _soma_impostos(det)
        )
        ean = _txt(prod, "cEAN")
        nota.itens.append(
            ItemNota(
                numero=int(det.get("nItem") or len(nota.itens) + 1),
                codigo=(_txt(prod, "cProd") or str(len(nota.itens) + 1))[:60],
                ean=ean if ean and ean.upper() != "SEM GTIN" else None,
                descricao=" ".join((_txt(prod, "xProd") or "").split())[:120],
                unidade=(_txt(prod, "uCom") or "UN")[:6],
                quantidade=qtd,
                valor_unitario=_dec(prod, "vUnCom"),
                custo=max(ZERO, custo.quantize(Decimal("0.01"), ROUND_HALF_UP)),
            )
        )
    if not nota.itens:
        raise _erro("A nota não tem itens.")
    for dup in inf.findall(f"{NS}cobr/{NS}dup"):
        venc = _txt(dup, "dVenc")
        valor = _dec(dup, "vDup")
        if not venc or valor <= 0:
            continue
        try:
            vencimento = date.fromisoformat(venc)
        except ValueError as erro:
            raise _erro("Vencimento de duplicata inválido.") from erro
        nota.duplicatas.append(Duplicata(_txt(dup, "nDup"), vencimento, valor))
    return nota


async def _fornecedor(db: AsyncSession, loja_id: uuid.UUID, nota: NotaLida) -> Fornecedor | None:
    if nota.emitente_documento:
        f = await db.scalar(
            select(Fornecedor).where(
                Fornecedor.loja_id == loja_id, Fornecedor.documento == nota.emitente_documento
            )
        )
        if f is not None:
            return f
    nomes = [n.lower() for n in (nota.emitente_fantasia, nota.emitente_nome) if n]
    return await db.scalar(
        select(Fornecedor).where(
            Fornecedor.loja_id == loja_id, func.lower(Fornecedor.nome).in_(nomes)
        )
    )


async def _ja_importada(db: AsyncSession, loja_id: uuid.UUID, chave: str) -> NotaCompra | None:
    return await db.scalar(
        select(NotaCompra).where(NotaCompra.loja_id == loja_id, NotaCompra.chave == chave)
    )


async def previa(db: AsyncSession, loja: Loja, nota: NotaLida) -> dict[str, Any]:
    forn = await _fornecedor(db, loja.id, nota)
    depara: dict[str, ItemFornecedor] = {}
    if forn is not None:
        depara = {
            d.codigo: d
            for d in await db.scalars(
                select(ItemFornecedor).where(
                    ItemFornecedor.loja_id == loja.id, ItemFornecedor.fornecedor_id == forn.id
                )
            )
        }
    insumos = list(
        await db.scalars(select(Insumo).where(Insumo.loja_id == loja.id, Insumo.ativo.is_(True)))
    )
    por_id = {i.id: i for i in insumos}
    por_nome = {i.nome.lower(): i for i in insumos}
    itens = []
    for it in nota.itens:
        sugestao, fator, origem = None, Decimal("1"), None
        d = depara.get(it.codigo)
        if d is not None and d.insumo_id in por_id:
            sugestao, fator, origem = por_id[d.insumo_id], d.fator, "anterior"
        elif it.descricao.lower() in por_nome:
            sugestao, origem = por_nome[it.descricao.lower()], "nome"
        itens.append(
            {
                "numero": it.numero,
                "codigo": it.codigo,
                "ean": it.ean,
                "descricao": it.descricao,
                "unidade": it.unidade,
                "quantidade": numero(it.quantidade),
                "valor_unitario": str(it.valor_unitario),
                "custo": str(it.custo),
                "insumo_id": str(sugestao.id) if sugestao else None,
                "insumo": sugestao.nome if sugestao else None,
                "insumo_unidade": sugestao.unidade if sugestao else None,
                "fator": numero(fator),
                "sugestao": origem,
            }
        )
    ja = await _ja_importada(db, loja.id, nota.chave)
    destino_ok = (
        not loja.cnpj
        or not nota.destinatario_documento
        or _digitos(loja.cnpj) == nota.destinatario_documento
    )
    return {
        "chave": nota.chave,
        "numero": nota.numero,
        "serie": nota.serie,
        "emitida_em": nota.emitida_em.isoformat() if nota.emitida_em else None,
        "emitente": {
            "documento": nota.emitente_documento,
            "nome": nota.emitente_nome,
            "fantasia": nota.emitente_fantasia,
        },
        "fornecedor": {"id": str(forn.id), "nome": forn.nome} if forn else None,
        "total": str(nota.total),
        "itens": itens,
        "duplicatas": [
            {"numero": d.numero, "vencimento": d.vencimento.isoformat(), "valor": str(d.valor)}
            for d in nota.duplicatas
        ],
        "ja_importada": ja is not None,
        # A nota foi emitida para outro CNPJ (aviso, não impede).
        "outro_destinatario": not destino_ok,
    }


@dataclass
class Mapeamento:
    numero: int
    insumo_id: uuid.UUID | None  # None = item fora do estoque (só entra na conta)
    fator: Decimal = Decimal("1")


async def importar(
    db: AsyncSession,
    loja: Loja,
    nota: NotaLida,
    *,
    mapeamento: list[Mapeamento],
    pago: bool,
    forma_pagamento: str | None,
    usuario_id: uuid.UUID,
) -> tuple[NotaCompra, list[ContaPagar], list[estoque.Resultado]]:
    if await _ja_importada(db, loja.id, nota.chave):
        raise ErroApi("nota_ja_importada", "Esta nota já foi importada.", 409)
    por_numero = {m.numero: m for m in mapeamento}
    itens_nota = {i.numero: i for i in nota.itens}
    if set(por_numero) - set(itens_nota):
        raise ErroApi("item_invalido", "Um dos itens informados não está na nota.", 422)
    insumo_ids = {m.insumo_id for m in mapeamento if m.insumo_id}
    insumos = {
        i.id: i
        for i in await db.scalars(
            select(Insumo).where(Insumo.loja_id == loja.id, Insumo.id.in_(insumo_ids))
        )
    }
    if insumo_ids - set(insumos):
        raise ErroApi("insumo_nao_encontrado", "Um dos insumos escolhidos não existe.", 404)

    forn = await _fornecedor(db, loja.id, nota)
    if forn is None:
        nome = nota.emitente_fantasia or nota.emitente_nome
        existe = await db.scalar(
            select(func.count()).where(
                Fornecedor.loja_id == loja.id, func.lower(Fornecedor.nome) == nome.lower()
            )
        )
        forn = Fornecedor(
            loja_id=loja.id,
            nome=(f"{nome} ({nota.emitente_documento})" if existe else nome)[:80],
            documento=nota.emitente_documento
            if nota.emitente_documento and len(nota.emitente_documento) in (11, 14)
            else None,
            telefone=nota.emitente_telefone
            if nota.emitente_telefone and len(nota.emitente_telefone) in (10, 11)
            else None,
        )
        db.add(forn)
        await db.flush()

    documento = f"NF-e {nota.numero or nota.chave[25:34]}"
    parcelas = nota.duplicatas or [Duplicata(None, hoje(loja), nota.total)]
    contas: list[ContaPagar] = []
    for n, dup in enumerate(parcelas, start=1):
        sufixo = f" · parcela {n}/{len(parcelas)}" if len(parcelas) > 1 else ""
        c = ContaPagar(
            loja_id=loja.id,
            fornecedor_id=forn.id,
            descricao=f"{forn.nome} · {documento}{sufixo}"[:120],
            documento=(f"{documento}{'/' + dup.numero if dup.numero else ''}")[:60],
            valor=dup.valor,
            vencimento=dup.vencimento,
            status="paga" if pago else "aberta",
            pago_em=datetime.now(UTC) if pago else None,
            pago_por=usuario_id if pago else None,
            forma_pagamento=forma_pagamento if pago else None,
            observacao=f"Chave {nota.chave}",
            criada_por=usuario_id,
        )
        db.add(c)
        contas.append(c)
    await db.flush()

    # Soma por insumo (dois itens da nota podem ser o mesmo insumo).
    entradas: dict[uuid.UUID, tuple[Decimal, Decimal]] = {}
    for num, m in por_numero.items():
        if m.insumo_id is None:
            continue
        if m.fator <= 0:
            raise ErroApi("fator_invalido", "O fator de conversão deve ser maior que zero.", 422)
        it = itens_nota[num]
        qtd, custo = entradas.get(m.insumo_id, (Decimal("0"), Decimal("0")))
        entradas[m.insumo_id] = (qtd + it.quantidade * m.fator, custo + it.custo)
    resultados = []
    motivo = f"Compra · {forn.nome} · {documento}"[:200]
    for insumo_id, (qtd, custo) in entradas.items():
        qtd = qtd.quantize(Decimal("0.001"), ROUND_HALF_UP)
        if qtd <= 0:
            raise ErroApi("quantidade_invalida", "A quantidade convertida ficou zero.", 422)
        ins, r = await estoque.movimentar(
            db,
            loja_id=loja.id,
            insumo_id=insumo_id,
            tipo="entrada",
            quantidade=qtd,
            motivo=motivo,
            usuario_id=usuario_id,
            custo=custo,
            conta_pagar_id=contas[0].id,
        )
        ins.fornecedor_id = forn.id
        resultados.append(r)

    # Lembra o de-para para a próxima nota deste fornecedor.
    existentes = {
        d.codigo: d
        for d in await db.scalars(
            select(ItemFornecedor).where(
                ItemFornecedor.loja_id == loja.id, ItemFornecedor.fornecedor_id == forn.id
            )
        )
    }
    for num, m in por_numero.items():
        if m.insumo_id is None:
            continue
        codigo = itens_nota[num].codigo
        d = existentes.get(codigo)
        if d is None:
            d = ItemFornecedor(loja_id=loja.id, fornecedor_id=forn.id, codigo=codigo)
            db.add(d)
            existentes[codigo] = d
        d.insumo_id = m.insumo_id
        d.fator = m.fator

    registro = NotaCompra(
        loja_id=loja.id,
        chave=nota.chave,
        numero=nota.numero,
        serie=nota.serie,
        emitida_em=nota.emitida_em,
        fornecedor_id=forn.id,
        valor_total=nota.total,
        conta_pagar_id=contas[0].id,
        itens=len(entradas),
        importada_por=usuario_id,
    )
    db.add(registro)
    await db.flush()
    registrar(
        db,
        loja.id,
        "estoque.nota_importada",
        ref_tabela="nota_compra",
        ref_id=registro.id,
        usuario_id=usuario_id,
        dados={
            "fornecedor": forn.nome,
            "numero": nota.numero,
            "total": str(nota.total),
            "parcelas": len(contas),
            "insumos": len(entradas),
        },
    )
    return registro, contas, resultados


def saida_nota(n: NotaCompra, fornecedor: str | None) -> dict[str, Any]:
    return {
        "id": str(n.id),
        "chave": n.chave,
        "numero": n.numero,
        "serie": n.serie,
        "emitida_em": n.emitida_em.isoformat() if n.emitida_em else None,
        "fornecedor": fornecedor,
        "valor_total": str(n.valor_total),
        "itens": n.itens,
        "conta_pagar_id": str(n.conta_pagar_id) if n.conta_pagar_id else None,
        "importada_em": n.criado_em.isoformat() if n.criado_em else None,
    }
