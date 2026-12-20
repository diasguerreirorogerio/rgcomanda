"""Comissão por garçom sobre o consumo das mesas dele."""

from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Usuario
from tests.fabrica import criar_usuario, logar
from tests.util_melhorias import abrir_turno, cenario, pagar_e_fechar, pedir


async def test_comissao_padrao_e_do_garcom(db: AsyncSession, client: AsyncClient) -> None:
    loja, h, _, _, burger, _, mesa = await cenario(db, client, perfil="dono")
    r = await client.get("/api/admin/config", headers=h)
    cfg = r.json()
    assert cfg["comissao_pct"] == "0.00"
    cfg.pop("pix_ativo")
    r = await client.put("/api/admin/config", json={**cfg, "comissao_pct": "5"}, headers=h)
    assert r.status_code == 200, r.text and r.json()["comissao_pct"] == "5.00"

    r = await client.post(
        "/api/admin/usuarios",
        json={
            "nome": "Joana",
            "email": "joana@teste.com.br",
            "senha": "senha-forte-123",
            "perfil": "atendente",
            "comissao_percentual": "8.00",
        },
        headers=h,
    )
    assert r.status_code == 201, r.text and r.json()["comissao_percentual"] == "8.00"
    joana = await db.scalar(select(Usuario).where(Usuario.email == "joana@teste.com.br"))
    pedro = await criar_usuario(db, loja, "atendente")

    for garcom, qtd in ((joana, 2), (pedro, 1)):
        hg = await logar(client, loja, garcom, "senha-forte-123")
        r = await client.post(
            f"/api/atendente/pontos/{mesa.id}/pedidos",
            json={"itens": [{"produto_id": str(burger.id), "quantidade": qtd}]},
            headers={**hg, "Idempotency-Key": f"k-{garcom.id}"},
        )
        assert r.status_code == 201, r.text
        if not (await client.get("/api/caixa/turnos/atual", headers=h)).json():
            await abrir_turno(client, h)
        await pagar_e_fechar(client, h, r.json()["sessao"]["id"])
    # Conta sem garçom (pedido pelo QR) não entra.
    p = await pedir(client, mesa, (burger, 1))
    await pagar_e_fechar(client, h, p["sessao"]["id"])

    linhas = (await client.get("/api/admin/relatorios", headers=h)).json()["comissoes"]
    por_nome = {linha["garcom"]: linha for linha in linhas}
    assert por_nome["Joana"]["consumo"] == "40.00"
    assert por_nome["Joana"]["percentual"] == "8.00"
    assert por_nome["Joana"]["comissao"] == "3.20"
    assert por_nome[pedro.nome]["percentual"] == "5.00"
    assert por_nome[pedro.nome]["comissao"] == "1.00"
    assert len(linhas) == 2

    # Voltar ao percentual da loja.
    r = await client.patch(
        f"/api/admin/usuarios/{joana.id}", json={"comissao_percentual": None}, headers=h
    )
    assert r.json()["comissao_percentual"] is None
    r = await client.get("/api/admin/relatorios/comissoes.csv", headers=h)
    assert r.status_code == 200 and "comissao" in r.text
    assert Decimal("2.00") == Decimal(
        {
            x["garcom"]: x
            for x in (await client.get("/api/admin/relatorios", headers=h)).json()["comissoes"]
        }["Joana"]["comissao"]
    )
