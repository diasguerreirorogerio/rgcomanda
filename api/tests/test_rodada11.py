"""Motivo do chamado, limite de desconto do gerente, relatórios de caixa e
descontos e cardápio em PDF."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chamado, Produto
from app.services.cardapio_pdf import _reais, _texto
from tests.fabrica import criar_loja, criar_produto, criar_usuario, hoje_na_loja, logar
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir


async def test_motivo_do_chamado_e_tempo_de_resposta(client: AsyncClient, db: AsyncSession) -> None:
    _, h, _, _, _, _, mesa = await cenario(db, client)
    url = f"/api/publico/{mesa.qr_token}/chamados"
    r = await client.post(url, json={"tipo": "garcom", "motivo": "<b>oi</b>"})
    assert r.status_code == 422
    r = await client.post(url, json={"tipo": "garcom", "motivo": "copo_gelo"})
    assert r.status_code == 201, r.text
    [c] = (await client.get("/api/atendente/chamados", headers=h)).json()
    assert c["motivo"] == "copo_gelo"

    ontem = (hoje_na_loja() - timedelta(days=1)).isoformat()

    async def tempo() -> float | None:
        r = await client.get(f"/api/admin/relatorios?de={ontem}", headers=h)
        return r.json()["resumo"]["tempo_medio_chamado_min"]

    assert await tempo() is None  # ainda aberto
    await db.execute(update(Chamado).values(criado_em=datetime.now(UTC) - timedelta(minutes=3)))
    await db.commit()
    await client.patch(f"/api/atendente/chamados/{c['id']}", json={"status": "atendido"}, headers=h)
    assert await tempo() == 3.0
    assert (await db.scalar(select(Chamado.atendido_por))) is not None


async def test_limite_de_desconto_do_gerente(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0")
    dono = await criar_usuario(db, loja, "dono", email="dono@t.com.br")
    hd = await logar(client, loja, dono)
    cfg = (await client.get("/api/admin/config", headers=h)).json()
    cfg.pop("pix_ativo")
    assert cfg["desconto_max_gerente_pct"] == "100.00"
    novo = {**cfg, "desconto_max_gerente_pct": "10"}
    r = await client.put("/api/admin/config", json=novo, headers=h)
    assert (r.status_code, r.json()["erro"]) == (403, "somente_dono")
    assert (await client.put("/api/admin/config", json=novo, headers=hd)).status_code == 200
    # Gerente salva o resto; sem o campo, o limite continua.
    sem = {k: v for k, v in cfg.items() if k != "desconto_max_gerente_pct"}
    r = await client.put("/api/admin/config", json=sem, headers=h)
    assert r.json()["desconto_max_gerente_pct"] == "10.00"

    sid = (await pedir(client, mesa, (burger, "2")))["sessao"]["id"]  # R$ 40,00
    url = f"/api/caixa/sessoes/{sid}/desconto"

    async def dar(valor: str, quem: dict):  # type: ignore[no-untyped-def]
        return await client.put(url, json={"valor": valor, "motivo": "demora"}, headers=quem)

    assert (await dar("4.00", h)).status_code == 200
    r = await dar("4.01", h)
    assert r.status_code == 403
    assert (r.json()["erro"], r.json()["detalhes"]["maximo"]) == (
        "desconto_acima_do_limite",
        "4.00",
    )
    assert "10%" in r.json()["mensagem"]
    assert (await dar("20.00", hd)).status_code == 200
    # Baixar o que o dono deu pode, mesmo ainda acima do limite.
    assert (await dar("15.00", h)).status_code == 200
    assert (await dar("0.00", h)).status_code == 200


async def test_relatorios_de_descontos_e_caixas(client: AsyncClient, db: AsyncSession) -> None:
    _, h, u, _, burger, _, mesa = await cenario(db, client, taxa_servico_pct="0")
    t = await abrir_turno(client, h)
    sid = (await pedir(client, mesa, (burger, "1")))["sessao"]["id"]
    for valor, motivo in (("1.00", "engano"), ("5.00", "demora")):
        await client.put(
            f"/api/caixa/sessoes/{sid}/desconto",
            json={"valor": valor, "motivo": motivo},
            headers=h,
        )
    await pagar_e_fechar(client, h, sid)
    r = await client.post(
        f"/api/caixa/turnos/{t['id']}/fechar", json={"valor_contado": "113.00"}, headers=h
    )
    assert r.status_code == 200, r.text
    rel = (await client.get("/api/admin/relatorios", headers=h)).json()
    [d] = rel["descontos"]
    assert (d["conta"], d["valor"], d["motivo"], d["por"]) == ("Mesa 01", "5.00", "demora", u.nome)
    [c] = rel["caixas"]
    assert (c["operador"], c["recebido"], c["esperado"], c["contado"], c["diferenca"]) == (
        u.nome,
        "15.00",
        "115.00",
        "113.00",
        "-2.00",
    )
    csv = await client.get("/api/admin/relatorios/caixas.csv", headers=h)
    assert csv.status_code == 200 and "-2,00" in csv.text

    # Outra loja não vê nada disso.
    outra = await criar_loja(db)
    ho = await logar(client, outra, await criar_usuario(db, outra, "dono", email="o@t.com.br"))
    rel = (await client.get("/api/admin/relatorios", headers=ho)).json()
    assert rel["descontos"] == [] and rel["caixas"] == []


async def test_cardapio_em_pdf(client: AsyncClient, db: AsyncSession) -> None:
    loja, h, _, cat, burger, _, _ = await cenario(db, client)
    burger.nome, burger.descricao = "X-Tudo <b> & cia 🍔", "Pão, queijo & “molho” 😋"
    for i in range(120):
        await criar_produto(db, loja, cat, f"Item {i}", preco=Decimal("1234.50"))
    await db.commit()
    for q in ("", "?descricao=false"):
        r = await client.get(f"/api/admin/cardapio.pdf{q}", headers=h)
        assert r.status_code == 200, r.text
        assert r.content.startswith(b"%PDF") and r.content.count(b"/Type /Page\n") > 1
    await db.execute(update(Produto).values(disponivel=False))
    await db.commit()
    from app.services.cardapio import invalidar_cache

    await invalidar_cache(loja.id)
    r = await client.get("/api/admin/cardapio.pdf", headers=h)
    assert (r.status_code, r.json()["erro"]) == (404, "cardapio_vazio")

    assert (_reais("1234567.5"), _reais("9.90")) == ("R$ 1.234.567,50", "R$ 9,90")
    assert _texto("Café 🍔  da manhã") == "Café da manhã"
