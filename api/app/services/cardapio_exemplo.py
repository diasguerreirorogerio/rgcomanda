"""Cardápio de exemplo de padaria/lanchonete.

Usado no seed de desenvolvimento e, na Fase 9, no onboarding de lojas novas.
"""

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Categoria,
    GrupoAdicional,
    OpcaoAdicional,
    Produto,
    ProdutoGrupoAdicional,
    Sugestao,
)

D = Decimal

GRUPOS = {
    "leite": ("Tipo de leite", 1, 1, [("Integral", "0"), ("Desnatado", "0"), ("Vegetal", "2.00")]),
    "extras_lanche": (
        "Extras",
        0,
        3,
        [("Queijo extra", "3.00"), ("Presunto extra", "3.00"), ("Ovo", "2.50"), ("Bacon", "4.00")],
    ),
    "pao": (
        "Tipo de pão",
        1,
        1,
        [("Pão francês", "0"), ("Pão de forma", "0"), ("Integral", "1.50")],
    ),
    "acucar": ("Açúcar", 0, 1, [("Com açúcar", "0"), ("Sem açúcar", "0"), ("Adoçante", "0")]),
}

# (categoria, horário, [(nome, descrição, preço, setor, destaque, grupos)])
CATEGORIAS = [
    (
        "Café da manhã",
        {"inicio": "06:00", "fim": "11:00"},
        [
            (
                "Pão na chapa",
                "Pão francês tostado na chapa com manteiga.",
                "7.00",
                "chapa",
                True,
                [],
            ),
            (
                "Misto quente",
                "Presunto e queijo no pão, prensado na chapa.",
                "14.00",
                "chapa",
                True,
                ["pao", "extras_lanche"],
            ),
            (
                "Tapioca de queijo",
                "Tapioca recheada com queijo coalho.",
                "15.00",
                "cozinha",
                False,
                ["extras_lanche"],
            ),
        ],
    ),
    (
        "Cafés",
        None,
        [
            (
                "Café expresso",
                "Expresso curto, grão 100% arábica.",
                "6.00",
                "bar",
                False,
                ["acucar"],
            ),
            ("Café com leite", "Na xícara grande.", "8.00", "bar", False, ["leite", "acucar"]),
            (
                "Cappuccino",
                "Expresso, leite vaporizado e canela.",
                "11.50",
                "bar",
                True,
                ["leite", "acucar"],
            ),
        ],
    ),
    (
        "Salgados",
        None,
        [
            ("Coxinha", "Frango com catupiry.", "8.50", "balcao", False, []),
            ("Pão de queijo (porção)", "6 unidades.", "12.00", "balcao", False, []),
            ("Esfiha de carne", "Massa fina, assada na hora.", "7.50", "balcao", False, []),
        ],
    ),
    (
        "Bebidas",
        None,
        [
            ("Suco de laranja", "Natural, 400 ml.", "10.00", "bar", False, ["acucar"]),
            ("Refrigerante lata", "350 ml.", "6.50", "nenhum", False, []),
            ("Água mineral", "500 ml, com ou sem gás.", "4.50", "nenhum", False, []),
        ],
    ),
]

SUGESTOES = [
    ("Misto quente", "Suco de laranja"),
    ("Misto quente", "Café com leite"),
    ("Pão na chapa", "Café com leite"),
    ("Coxinha", "Refrigerante lata"),
    ("Pão de queijo (porção)", "Café expresso"),
]


async def criar_cardapio_exemplo(db: AsyncSession, loja_id: uuid.UUID) -> bool:
    """Cria o cardápio de exemplo se a loja ainda não tiver categorias.
    Não faz commit. Devolve True se criou."""
    ja_tem = await db.scalar(select(func.count()).where(Categoria.loja_id == loja_id))
    if ja_tem:
        return False

    grupos: dict[str, uuid.UUID] = {}
    for chave, (nome, minimo, maximo, opcoes) in GRUPOS.items():
        g = GrupoAdicional(
            loja_id=loja_id,
            nome=nome,
            min_escolhas=minimo,
            max_escolhas=maximo,
            obrigatorio=minimo >= 1,
        )
        db.add(g)
        await db.flush()
        grupos[chave] = g.id
        db.add_all(
            OpcaoAdicional(loja_id=loja_id, grupo_id=g.id, nome=n, preco_extra=D(p), ordem=i)
            for i, (n, p) in enumerate(opcoes)
        )

    produtos: dict[str, uuid.UUID] = {}
    for ordem_cat, (nome_cat, horario, itens) in enumerate(CATEGORIAS):
        cat = Categoria(loja_id=loja_id, nome=nome_cat, ordem=ordem_cat, horario_disponivel=horario)
        db.add(cat)
        await db.flush()
        for ordem, (nome, desc, preco, setor, destaque, chaves) in enumerate(itens):
            p = Produto(
                loja_id=loja_id,
                categoria_id=cat.id,
                nome=nome,
                descricao=desc,
                preco=D(preco),
                setor_preparo=setor,
                destaque=destaque,
                ordem=ordem,
            )
            db.add(p)
            await db.flush()
            produtos[nome] = p.id
            db.add_all(
                ProdutoGrupoAdicional(loja_id=loja_id, produto_id=p.id, grupo_id=grupos[c], ordem=i)
                for i, c in enumerate(chaves)
            )

    db.add_all(
        Sugestao(loja_id=loja_id, produto_id=produtos[a], produto_sugerido_id=produtos[b], ordem=i)
        for i, (a, b) in enumerate(SUGESTOES)
    )
    await db.flush()
    return True
