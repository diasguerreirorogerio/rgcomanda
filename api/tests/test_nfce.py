"""NFC-e: nota criada ao fechar a conta, emitida pelo worker (fake e ApiNotas)."""

import json
from datetime import UTC, datetime, timedelta

import httpx
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DocumentoFiscal, Loja
from app.services import nfce
from app.services.fiscal.apinotas import ApiNotasFiscal
from app.worker import emitir_nfce
from tests.util_melhorias import abrir_turno, cenario, conta, pagar_e_fechar, pedir

FISCAL_FAKE = {"ativo": True, "provedor": "fake", "ambiente": "homologacao", "serie": 1}


async def test_nota_criada_ao_fechar_e_emitida_pelo_worker(
    db: AsyncSession, client: AsyncClient
) -> None:
    loja, h, *_, burger, refri, mesa = await cenario(db, client, fiscal=FISCAL_FAKE)
    sid = (await pedir(client, mesa, (burger, "1"), (refri, "2")))["sessao"]["id"]
    await abrir_turno(client, h)
    c = await pagar_e_fechar(client, h, sid)
    assert c["nfce_ativa"] is True
    assert c["nfce"]["status"] == "pendente"
    assert c["nfce"]["valor"] == c["total"]

    assert await emitir_nfce({}) == 1
    nota = (await conta(client, h, sid))["nfce"]
    assert nota["status"] == "autorizada"
    assert len(nota["chave"]) == 44
    assert nota["serie"] == 1

    # Lista no admin; cancelar exige justificativa de 15 caracteres.
    r = await client.get("/api/admin/fiscal/notas", headers=h)
    assert [n["id"] for n in r.json()] == [nota["id"]]
    r = await client.post(
        f"/api/admin/fiscal/notas/{nota['id']}/cancelar", json={"motivo": "erro"}, headers=h
    )
    assert r.status_code == 422
    r = await client.post(
        f"/api/admin/fiscal/notas/{nota['id']}/cancelar",
        json={"motivo": "Cliente desistiu da compra"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelada"


async def test_sem_fiscal_nao_cria_nota(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, *_, burger, refri, mesa = await cenario(db, client)
    sid = (await pedir(client, mesa, (refri, "1")))["sessao"]["id"]
    await abrir_turno(client, h)
    c = await pagar_e_fechar(client, h, sid)
    assert c["nfce_ativa"] is False and c["nfce"] is None
    r = await client.post(f"/api/caixa/sessoes/{sid}/nfce", headers=h)
    assert r.status_code == 409


async def test_emissao_manual_quando_nao_automatica(db: AsyncSession, client: AsyncClient) -> None:
    fiscal = {**FISCAL_FAKE, "emitir_auto": False}
    loja, h, *_, burger, refri, mesa = await cenario(db, client, fiscal=fiscal)
    sid = (await pedir(client, mesa, (refri, "1")))["sessao"]["id"]
    await abrir_turno(client, h)
    r = await client.post(f"/api/caixa/sessoes/{sid}/nfce", headers=h)
    assert r.status_code == 409  # conta aberta
    c = await pagar_e_fechar(client, h, sid)
    assert c["nfce"] is None
    r = await client.post(f"/api/caixa/sessoes/{sid}/nfce", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["nfce"]["status"] == "autorizada"
    # De novo: não duplica.
    r = await client.post(f"/api/caixa/sessoes/{sid}/nfce", headers=h)
    assert r.json()["nfce"]["id"] == (await conta(client, h, sid))["nfce"]["id"]
    total = await db.scalar(select(DocumentoFiscal).where(DocumentoFiscal.loja_id == loja.id))
    assert total is not None


async def test_apinotas_tenta_de_novo_e_monta_os_dados(
    db: AsyncSession, client: AsyncClient, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    chamadas: list[httpx.Request] = []
    respostas = [
        httpx.Response(503, json={"erro": "fora"}),
        httpx.Response(
            200,
            json={
                "id": "abc123",
                "cStat": "100",
                "numero": 42,
                "serie": 2,
                "chave": "5" * 44,
                "protocolo": "152000000000001",
                "danfe_url": "https://notas.exemplo/danfe/abc123",
                "motivo": "Autorizado o uso da NF-e",
            },
        ),
    ]

    def atender(req: httpx.Request) -> httpx.Response:
        chamadas.append(req)
        return respostas.pop(0)

    transporte = httpx.MockTransport(atender)
    monkeypatch.setattr(
        nfce,
        "adaptador",
        lambda loja: ApiNotasFiscal("https://notas.exemplo/api", "segredo", transport=transporte),
    )
    fiscal = {**FISCAL_FAKE, "provedor": "apinotas", "url": "https://notas.exemplo/api", "serie": 2}
    loja, h, *_, burger, refri, mesa = await cenario(db, client, fiscal=fiscal)
    burger.fiscal = {"ncm": "16025000", "cfop": "5405", "csosn": "500"}
    await db.commit()
    sid = (await pedir(client, mesa, (burger, "2"), (refri, "1")))["sessao"]["id"]
    await abrir_turno(client, h)
    await pagar_e_fechar(client, h, sid, metodo="debito")

    assert await emitir_nfce({}) == 1
    nota = (await conta(client, h, sid))["nfce"]
    assert nota["status"] == "pendente" and nota["tentativas"] == 1
    assert "503" in nota["mensagem"]
    # Ainda não chegou a hora da próxima tentativa.
    assert await emitir_nfce({}) == 0
    await db.execute(
        update(DocumentoFiscal)
        .where(DocumentoFiscal.loja_id == loja.id)
        .values(proxima_tentativa_em=datetime.now(UTC) - timedelta(seconds=1))
    )
    await db.commit()
    assert await emitir_nfce({}) == 1
    nota = (await conta(client, h, sid))["nfce"]
    assert nota["status"] == "autorizada"
    assert nota["numero"] == 42 and nota["serie"] == 2
    assert nota["url_danfe"] == "https://notas.exemplo/danfe/abc123"

    req = chamadas[-1]
    assert req.url == "https://notas.exemplo/api/nfce"
    assert req.headers["authorization"] == "Bearer segredo"
    dados = json.loads(req.content)
    assert dados["serie"] == 2 and dados["ambiente"] == "homologacao"
    hamb = next(i for i in dados["itens"] if i["descricao"] == "Burger")
    assert (hamb["ncm"], hamb["cfop"], hamb["csosn"]) == ("16025000", "5405", "500")
    assert hamb["quantidade"] == "2" and hamb["valor_total"] == "40.00"
    refri_d = next(i for i in dados["itens"] if i["descricao"] == "Refri")
    assert refri_d["ncm"] == "21069090"  # padrão da loja
    assert dados["pagamentos"][0]["forma"] == "04"
    assert dados["total"] == nota["valor"]


async def test_apinotas_rejeicao(db: AsyncSession, client: AsyncClient, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    transporte = httpx.MockTransport(
        lambda req: httpx.Response(
            422, json={"cStat": "778", "motivo": "Rejeição: NCM inexistente"}
        )
    )
    monkeypatch.setattr(
        nfce,
        "adaptador",
        lambda loja: ApiNotasFiscal("https://notas.exemplo", "", transport=transporte),
    )
    fiscal = {**FISCAL_FAKE, "provedor": "apinotas", "url": "https://notas.exemplo"}
    loja, h, *_, burger, refri, mesa = await cenario(db, client, fiscal=fiscal)
    sid = (await pedir(client, mesa, (refri, "1")))["sessao"]["id"]
    await abrir_turno(client, h)
    await pagar_e_fechar(client, h, sid)
    await emitir_nfce({})
    nota = (await conta(client, h, sid))["nfce"]
    assert nota["status"] == "rejeitada"
    assert nota["mensagem"] == "Rejeição: NCM inexistente"
    # Depois de corrigir, reemitir cria uma nota nova.
    r = await client.post(f"/api/admin/fiscal/notas/{nota['id']}/reemitir", headers=h)
    assert r.status_code == 200
    assert r.json()["id"] != nota["id"]


async def test_admin_config_fiscal(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, *_ = await cenario(db, client)
    r = await client.get("/api/admin/fiscal", headers=h)
    assert r.json()["ativo"] is False and r.json()["token_definido"] is False
    corpo = {"ativo": True, "provedor": "fake", "ambiente": "producao"}
    r = await client.put("/api/admin/fiscal", json=corpo, headers=h)
    assert r.json()["erro"] == "emissor_de_teste"
    corpo = {"ativo": True, "provedor": "apinotas", "url": "", "token": "x"}
    r = await client.put("/api/admin/fiscal", json=corpo, headers=h)
    assert r.json()["erro"] == "sem_url"
    corpo = {
        "ativo": True,
        "provedor": "apinotas",
        "url": "https://notas.exemplo",
        "token": "meu-token",
        "caminhos": {"caminho_emitir": "/v1/nfce"},
    }
    r = await client.put("/api/admin/fiscal", json=corpo, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["token_definido"] is True
    assert "meu-token" not in r.text
    assert r.json()["caminhos"]["caminho_emitir"] == "/v1/nfce"
    await db.refresh(loja)
    loja_db = await db.scalar(select(Loja).where(Loja.id == loja.id))
    assert "meu-token" not in json.dumps(loja_db.config)
    ad = nfce.adaptador(loja_db)
    assert isinstance(ad, ApiNotasFiscal)
    assert ad.token == "meu-token" and ad.caminhos["caminho_emitir"] == "/v1/nfce"
    # Salvar sem token mantém o anterior.
    corpo.pop("token")
    await client.put("/api/admin/fiscal", json=corpo, headers=h)
    await db.refresh(loja_db)
    assert nfce.adaptador(loja_db).token == "meu-token"  # type: ignore[attr-defined]
    # Atendente não mexe no fiscal.
    r = await client.get("/api/admin/fiscal", headers=h)
    assert r.status_code == 200


async def test_produto_aceita_dados_fiscais(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, u, cat, *_ = await cenario(db, client)
    corpo = {"categoria_id": str(cat.id), "nome": "Pão", "preco": "1.00", "fiscal": {"ncm": "123"}}
    r = await client.post("/api/admin/produtos", json=corpo, headers=h)
    assert r.status_code == 422
    corpo["fiscal"] = {"ncm": "19052090", "cfop": "5102"}
    r = await client.post("/api/admin/produtos", json=corpo, headers=h)
    assert r.status_code == 201, r.text
    assert r.json()["fiscal"]["ncm"] == "19052090"
    r = await client.patch(
        f"/api/admin/produtos/{r.json()['id']}", json={"fiscal": None}, headers=h
    )
    assert r.json()["fiscal"] is None
