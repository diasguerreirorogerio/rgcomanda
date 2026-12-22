"""Importar o XML da NF-e de compra: prévia, entrada no estoque, contas a pagar
por duplicata, de-para lembrado e nota repetida."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ContaPagar, Fornecedor, Insumo, ItemFornecedor, MovimentoEstoque
from app.services.nfe_compra import ler_xml
from tests.fabrica import criar_loja, criar_usuario, logar

CHAVE = "52261212345678000199550010000012341000012345"


def nota(chave: str = CHAVE, duplicatas: bool = True, doctype: str = "") -> str:
    dups = (
        """<cobr><fat><nFat>1234</nFat></fat>
        <dup><nDup>001</nDup><dVenc>2027-01-10</dVenc><vDup>100.00</vDup></dup>
        <dup><nDup>002</nDup><dVenc>2027-02-10</dVenc><vDup>98.50</vDup></dup></cobr>"""
        if duplicatas
        else ""
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>{doctype}
<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">
<NFe><infNFe Id="NFe{chave}" versao="4.00">
<ide><mod>55</mod><serie>1</serie><nNF>1234</nNF><dhEmi>2026-12-20T10:00:00-03:00</dhEmi></ide>
<emit><CNPJ>12345678000199</CNPJ><xNome>DISTRIBUIDORA BOA LTDA</xNome>
<xFant>Boa Distribuidora</xFant>
<enderEmit><fone>6233334444</fone></enderEmit></emit>
<dest><CNPJ>11222333000181</CNPJ><xNome>Padaria</xNome></dest>
<det nItem="1"><prod><cProd>PAO-50</cProd><cEAN>SEM GTIN</cEAN>
<xProd>PAO DE HAMBURGUER CX 50</xProd>
<uCom>CX</uCom><qCom>2.0000</qCom><vUnCom>40.00</vUnCom><vProd>80.00</vProd><vFrete>5.00</vFrete>
<vDesc>2.00</vDesc></prod><imposto><IPI><IPITrib><vIPI>1.00</vIPI></IPITrib></IPI></imposto></det>
<det nItem="2"><prod><cProd>CARNE</cProd><cEAN>7891234567895</cEAN><xProd>Carne</xProd>
<uCom>KG</uCom><qCom>3.0000</qCom><vUnCom>35.00</vUnCom><vProd>105.00</vProd></prod>
<imposto><ICMS><ICMS10><vICMSST>4.50</vICMSST></ICMS10></ICMS></imposto></det>
<det nItem="3"><prod><cProd>SACO</cProd><xProd>SACOLA PLASTICA</xProd>
<uCom>UN</uCom><qCom>1</qCom><vUnCom>5.00</vUnCom><vProd>5.00</vProd></prod></det>
<total><ICMSTot><vNF>198.50</vNF></ICMSTot></total>
{dups}
</infNFe></NFe>
<protNFe><infProt><chNFe>{chave}</chNFe></infProt></protNFe>
</nfeProc>"""


def test_ler_xml_custos_e_duplicatas() -> None:
    n = ler_xml(nota())
    assert n.chave == CHAVE and n.numero == "1234" and n.emitente_documento == "12345678000199"
    custos = {i.codigo: i.custo for i in n.itens}
    # 80 − 2 de desconto + 5 de frete + 1 de IPI; carne com 4,50 de ST.
    assert custos == {
        "PAO-50": Decimal("84.00"),
        "CARNE": Decimal("109.50"),
        "SACO": Decimal("5.00"),
    }
    assert n.itens[0].ean is None and n.itens[1].ean == "7891234567895"
    assert [d.valor for d in n.duplicatas] == [Decimal("100.00"), Decimal("98.50")]


async def test_xml_invalido(db: AsyncSession, client: AsyncClient) -> None:
    loja = await criar_loja(db)
    h = await logar(client, loja, await criar_usuario(db, loja, "gerente"))
    for xml in (
        "isto não é xml de jeito nenhum",
        "<raiz><outra/></raiz>",
        nota(doctype='<!DOCTYPE x [<!ENTITY a "aaaa">]>'),
    ):
        r = await client.post("/api/admin/compras/xml/previa", json={"xml": xml}, headers=h)
        assert r.status_code == 422 and r.json()["erro"] in ("xml_invalido", "validacao"), r.text


async def test_importar_nota(db: AsyncSession, client: AsyncClient) -> None:
    loja = await criar_loja(db, cnpj="11.222.333/0001-81")
    h = await logar(client, loja, await criar_usuario(db, loja, "gerente"))
    pao = Insumo(loja_id=loja.id, nome="Pão", unidade="un")
    carne = Insumo(loja_id=loja.id, nome="Carne", unidade="kg")
    db.add_all([pao, carne])
    await db.commit()

    r = await client.post("/api/admin/compras/xml/previa", json={"xml": nota()}, headers=h)
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["fornecedor"] is None and p["ja_importada"] is False
    assert p["outro_destinatario"] is False and p["total"] == "198.50"
    itens = {i["codigo"]: i for i in p["itens"]}
    # Mesmo nome sugere o insumo; o resto fica para a pessoa escolher.
    assert itens["CARNE"]["insumo_id"] == str(carne.id) and itens["CARNE"]["sugestao"] == "nome"
    assert itens["PAO-50"]["insumo_id"] is None

    r = await client.post(
        "/api/admin/compras/xml",
        json={
            "xml": nota(),
            "itens": [
                {"numero": 1, "insumo_id": str(pao.id), "fator": "50"},
                {"numero": 2, "insumo_id": str(carne.id)},
                {"numero": 3, "insumo_id": None},
            ],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert corpo["nota"]["numero"] == "1234" and corpo["nota"]["itens"] == 2
    assert [(c["valor"], c["vencimento"]) for c in corpo["contas"]] == [
        ("100.00", "2027-01-10"),
        ("98.50", "2027-02-10"),
    ]
    assert corpo["contas"][0]["fornecedor"]["nome"] == "Boa Distribuidora"
    assert "parcela 1/2" in corpo["contas"][0]["descricao"]
    assert len(corpo["contas"][0]["itens"]) == 2

    await db.refresh(pao)
    await db.refresh(carne)
    assert pao.saldo == Decimal("100") and pao.ultimo_custo == Decimal("0.8400")
    assert carne.saldo == Decimal("3") and carne.ultimo_custo == Decimal("36.5000")
    forn = await db.scalar(select(Fornecedor).where(Fornecedor.loja_id == loja.id))
    assert forn.documento == "12345678000199" and pao.fornecedor_id == forn.id
    assert await db.scalar(select(func.count()).select_from(ItemFornecedor)) == 2

    # A mesma nota de novo: recusa e não mexe em nada.
    r = await client.post("/api/admin/compras/xml/previa", json={"xml": nota()}, headers=h)
    assert (
        r.json()["ja_importada"] is True and r.json()["fornecedor"]["nome"] == "Boa Distribuidora"
    )
    r = await client.post(
        "/api/admin/compras/xml",
        json={"xml": nota(), "itens": [{"numero": 2, "insumo_id": str(carne.id)}]},
        headers=h,
    )
    assert r.status_code == 409 and r.json()["erro"] == "nota_ja_importada"
    assert await db.scalar(select(func.count()).select_from(MovimentoEstoque)) == 2

    # Próxima nota do mesmo fornecedor: o de-para (com o fator) vem pronto.
    outra = CHAVE[:-1] + "9"
    r = await client.post(
        "/api/admin/compras/xml/previa", json={"xml": nota(outra, duplicatas=False)}, headers=h
    )
    itens = {i["codigo"]: i for i in r.json()["itens"]}
    assert itens["PAO-50"]["insumo_id"] == str(pao.id) and itens["PAO-50"]["fator"] == "50"
    assert itens["PAO-50"]["sugestao"] == "anterior"
    r = await client.post(
        "/api/admin/compras/xml",
        json={
            "xml": nota(outra, duplicatas=False),
            "itens": [{"numero": 1, "insumo_id": str(pao.id), "fator": "50"}],
            "pago": True,
            "forma_pagamento": "Pix",
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    [conta] = r.json()["contas"]
    assert conta["valor"] == "198.50" and conta["status"] == "paga"

    notas = (await client.get("/api/admin/compras/notas", headers=h)).json()
    assert len(notas) == 2
    assert await db.scalar(select(func.count()).select_from(ContaPagar)) == 3

    # Outra loja não enxerga as notas nem o de-para.
    loja2 = await criar_loja(db, slug="outra-nfe")
    h2 = await logar(client, loja2, await criar_usuario(db, loja2, "dono"))
    assert (await client.get("/api/admin/compras/notas", headers=h2)).json() == []
    r = await client.post("/api/admin/compras/xml/previa", json={"xml": nota()}, headers=h2)
    assert r.json()["ja_importada"] is False and r.json()["fornecedor"] is None
    assert r.json()["outro_destinatario"] is False


async def test_insumo_de_outra_loja(db: AsyncSession, client: AsyncClient) -> None:
    loja = await criar_loja(db)
    h = await logar(client, loja, await criar_usuario(db, loja, "dono"))
    outra = await criar_loja(db, slug="outra-insumo")
    alheio = Insumo(loja_id=outra.id, nome="Pão", unidade="un")
    db.add(alheio)
    await db.commit()
    r = await client.post(
        "/api/admin/compras/xml",
        json={"xml": nota(), "itens": [{"numero": 1, "insumo_id": str(alheio.id)}]},
        headers=h,
    )
    assert r.status_code == 404
    assert await db.scalar(select(func.count()).select_from(ContaPagar)) == 0
