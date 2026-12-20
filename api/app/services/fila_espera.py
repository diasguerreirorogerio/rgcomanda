"""Lista de espera: o cliente entra na fila pelo QR da porta e recebe um aviso
pelo WhatsApp quando a equipe chama ("sua mesa está pronta").

- Cliente (sem login): `/f/<slug>` para entrar e `/fila/<token>` para ver a
  posição e desistir.
- Equipe (atendente, caixa, gerente, dono): vê a fila, põe alguém na fila,
  chama (com ou sem mesa), marca que sentou, desistiu ou não veio.
- Quando uma mesa fica livre, a equipe recebe o evento `fila.mesa_livre` com o
  próximo grupo que cabe nela, para chamar com um toque.

Config da loja (`loja.config["fila_espera"]`):
- `ativo`: aceita entrar na fila pelo QR;
- `max_pessoas`: maior grupo aceito pelo QR;
- `max_aguardando`: fila cheia a partir deste tamanho (0 = sem limite);
- `minutos_por_grupo`: estimativa de espera por grupo à frente;
- `tolerancia_min`: depois de chamado, quanto tempo a equipe espera;
- `texto_chamada`: mensagem do WhatsApp ({nome}, {loja}, {mesa}).
"""

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.erros import ErroApi
from app.models import FilaEspera, Loja, MensagemWhatsapp, PontoAtendimento, Sessao
from app.models.atendimento import STATUS_SESSAO_ATIVA
from app.services import whatsapp
from app.services.eventos import publicar, registrar
from app.services.fidelidade import mascarar, normalizar_telefone

TEXTO_CHAMADA = "Olá, {nome}! Sua mesa na {loja} está pronta{mesa}. Pode vir, estamos te esperando."
PADRAO: dict[str, Any] = {
    "ativo": False,
    "max_pessoas": 12,
    "max_aguardando": 50,
    "minutos_por_grupo": 8,
    "tolerancia_min": 10,
    "texto_chamada": TEXTO_CHAMADA,
}
ATIVOS = ("aguardando", "chamado")
TRANSICOES: dict[str, tuple[str, ...]] = {
    "aguardando": ("chamado", "sentou", "desistiu"),
    "chamado": ("chamado", "sentou", "desistiu", "nao_veio", "aguardando"),
    "sentou": (),
    "desistiu": (),
    "nao_veio": ("aguardando",),
}
# Um mesmo celular só ocupa um lugar na fila de cada loja.
MAX_ATIVOS_POR_TELEFONE = 1


def config_fila(loja: Loja) -> dict[str, Any]:
    return {**PADRAO, **((loja.config or {}).get("fila_espera") or {})}


def publico(loja: Loja, aguardando: int) -> dict[str, Any]:
    c = config_fila(loja)
    return {
        "ativo": bool(c["ativo"]),
        "nome": loja.nome,
        "logo_url": loja.logo_url,
        "cor_primaria": loja.cor_primaria,
        "max_pessoas": c["max_pessoas"],
        "aguardando": aguardando,
        "espera_estimada_min": aguardando * int(c["minutos_por_grupo"]),
        "cheia": bool(c["max_aguardando"]) and aguardando >= int(c["max_aguardando"]),
    }


def saida(
    f: FilaEspera,
    *,
    posicao: int | None = None,
    mesa: str | None = None,
    completo: bool = True,
    minutos_por_grupo: int = 8,
) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": str(f.id),
        "nome": f.nome,
        "pessoas": f.pessoas,
        "status": f.status,
        "posicao": posicao,
        "espera_estimada_min": (posicao - 1) * minutos_por_grupo if posicao else None,
        "mesa": mesa,
        "chamado_em": f.chamado_em.isoformat() if f.chamado_em else None,
        "criado_em": f.criado_em.isoformat() if f.criado_em else None,
    }
    if completo:
        base.update(
            telefone=f.telefone,
            observacao=f.observacao,
            origem=f.origem,
            ponto_id=str(f.ponto_id) if f.ponto_id else None,
            vezes_chamado=f.vezes_chamado,
        )
    else:
        base["telefone"] = mascarar(f.telefone) if f.telefone else None
    return base


async def contar_aguardando(db: AsyncSession, loja_id: uuid.UUID) -> int:
    return int(
        await db.scalar(
            select(func.count())
            .select_from(FilaEspera)
            .where(FilaEspera.loja_id == loja_id, FilaEspera.status == "aguardando")
        )
        or 0
    )


async def posicao(db: AsyncSession, f: FilaEspera) -> int | None:
    """1 = o próximo. Só para quem ainda espera."""
    if f.status != "aguardando":
        return None
    antes = await db.scalar(
        select(func.count())
        .select_from(FilaEspera)
        .where(
            FilaEspera.loja_id == f.loja_id,
            FilaEspera.status == "aguardando",
            FilaEspera.criado_em < f.criado_em,
        )
    )
    return int(antes or 0) + 1


async def entrar(
    db: AsyncSession,
    loja: Loja,
    *,
    nome: str,
    telefone: str | None,
    pessoas: int,
    observacao: str | None = None,
    origem: str = "qr",
    usuario_id: uuid.UUID | None = None,
) -> FilaEspera:
    c = config_fila(loja)
    nome = " ".join(nome.split())
    if len(nome) < 2:
        raise ErroApi("nome_invalido", "Informe o nome para chamar.", 422)
    tel = normalizar_telefone(telefone) if telefone else None
    if origem == "qr":
        if not c["ativo"]:
            raise ErroApi("fila_desligada", "Esta loja não está com lista de espera.", 404)
        if tel is None:
            raise ErroApi(
                "telefone_obrigatorio", "Informe o celular para receber o aviso da mesa.", 422
            )
        if pessoas > int(c["max_pessoas"]):
            raise ErroApi(
                "grupo_grande",
                f"Pela fila do QR, cabem grupos de até {c['max_pessoas']} pessoas. "
                "Fale com a equipe na porta.",
                422,
                {"max_pessoas": c["max_pessoas"]},
            )
        aguardando = await contar_aguardando(db, loja.id)
        if c["max_aguardando"] and aguardando >= int(c["max_aguardando"]):
            raise ErroApi("fila_cheia", "A fila está cheia agora. Fale com a equipe na porta.", 409)
    if tel is not None:
        ja = await db.scalar(
            select(FilaEspera).where(
                FilaEspera.loja_id == loja.id,
                FilaEspera.telefone == tel,
                FilaEspera.status.in_(ATIVOS),
            )
        )
        if ja is not None:
            if origem == "qr":
                raise ErroApi(
                    "ja_na_fila",
                    "Este celular já está na fila. Use o link que apareceu quando você entrou.",
                    409,
                )
            raise ErroApi("ja_na_fila", f"{ja.nome} já está na fila com este celular.", 409)
    f = FilaEspera(
        loja_id=loja.id,
        nome=nome[:60],
        telefone=tel,
        pessoas=pessoas,
        observacao=(observacao or "").strip()[:200] or None,
        origem=origem,
        status="aguardando",
        token=secrets.token_urlsafe(24),
        criado_por=usuario_id,
    )
    db.add(f)
    await db.flush()
    registrar(
        db,
        loja.id,
        "fila.entrou",
        ref_tabela="fila_espera",
        ref_id=f.id,
        usuario_id=usuario_id,
        dados={"origem": origem, "pessoas": pessoas},
    )
    return f


async def _mesa(db: AsyncSession, loja_id: uuid.UUID, ponto_id: uuid.UUID) -> PontoAtendimento:
    ponto = await db.scalar(
        select(PontoAtendimento).where(
            PontoAtendimento.loja_id == loja_id, PontoAtendimento.id == ponto_id
        )
    )
    if ponto is None or ponto.tipo != "mesa" or not ponto.ativo:
        raise ErroApi("mesa_invalida", "Escolha uma mesa ativa da loja.", 422)
    return ponto


async def mudar(
    db: AsyncSession,
    loja: Loja,
    f: FilaEspera,
    *,
    status: str,
    usuario_id: uuid.UUID | None,
    ponto_id: uuid.UUID | None = None,
) -> FilaEspera:
    """Muda o status. "chamado" de novo reenvia o aviso (cliente não viu)."""
    if status not in TRANSICOES.get(f.status, ()):
        raise ErroApi(
            "transicao_invalida",
            f"Não dá para passar de “{f.status}” para “{status}”.",
            409,
        )
    anterior = f.status
    agora = datetime.now(UTC)
    mesa: PontoAtendimento | None = None
    if ponto_id is not None:
        mesa = await _mesa(db, loja.id, ponto_id)
        f.ponto_id = mesa.id
    elif f.ponto_id is not None and status == "chamado":
        mesa = await db.get(PontoAtendimento, f.ponto_id)
    f.status = status
    f.atualizado_por = usuario_id
    if status == "chamado":
        f.chamado_em = agora
        f.vezes_chamado += 1
        await _avisar_whatsapp(db, loja, f, mesa)
    elif status == "aguardando":
        f.chamado_em = None
        f.encerrado_em = None
    else:
        f.encerrado_em = agora
    await db.flush()
    registrar(
        db,
        loja.id,
        "fila.atualizada",
        ref_tabela="fila_espera",
        ref_id=f.id,
        usuario_id=usuario_id,
        dados={"de": anterior, "para": status, "ponto_id": str(f.ponto_id or "")},
    )
    return f


async def _avisar_whatsapp(
    db: AsyncSession, loja: Loja, f: FilaEspera, mesa: PontoAtendimento | None
) -> bool:
    if not f.telefone or not whatsapp.ativo(loja):
        return False
    c = config_fila(loja)
    primeiro = f.nome.split()[0] if f.nome.split() else ""
    texto = whatsapp.montar_texto(
        c["texto_chamada"] or TEXTO_CHAMADA,
        nome=primeiro,
        loja=loja.nome,
        mesa=f" ({mesa.identificador})" if mesa else "",
    )
    db.add(
        MensagemWhatsapp(
            loja_id=loja.id,
            fila_espera_id=f.id,
            motivo=f"fila_chamada_{f.vezes_chamado}"[:20],
            telefone=whatsapp.numero_whatsapp(f.telefone),
            texto=texto,
            status="pendente",
            tentativas=0,
        )
    )
    return True


async def lista(db: AsyncSession, loja_id: uuid.UUID) -> list[tuple[FilaEspera, str | None]]:
    """Quem está ativo na fila (aguardando e chamados), na ordem de chegada."""
    linhas = await db.execute(
        select(FilaEspera, PontoAtendimento.identificador)
        .outerjoin(
            PontoAtendimento,
            (PontoAtendimento.loja_id == FilaEspera.loja_id)
            & (PontoAtendimento.id == FilaEspera.ponto_id),
        )
        .where(FilaEspera.loja_id == loja_id, FilaEspera.status.in_(ATIVOS))
        .order_by(FilaEspera.criado_em)
    )
    return [(f, m) for f, m in linhas.all()]


async def mesas_livres(db: AsyncSession, loja_id: uuid.UUID) -> list[PontoAtendimento]:
    ocupadas = select(Sessao.ponto_id).where(
        Sessao.loja_id == loja_id, Sessao.status.in_(STATUS_SESSAO_ATIVA)
    )
    return list(
        await db.scalars(
            select(PontoAtendimento)
            .where(
                PontoAtendimento.loja_id == loja_id,
                PontoAtendimento.tipo == "mesa",
                PontoAtendimento.ativo.is_(True),
                PontoAtendimento.id.not_in(ocupadas),
            )
            .order_by(PontoAtendimento.identificador)
        )
    )


async def proximo(db: AsyncSession, loja_id: uuid.UUID) -> FilaEspera | None:
    return await db.scalar(
        select(FilaEspera)
        .where(FilaEspera.loja_id == loja_id, FilaEspera.status == "aguardando")
        .order_by(FilaEspera.criado_em)
        .limit(1)
    )


async def mesa_liberada(db: AsyncSession, loja_id: uuid.UUID, ponto_id: uuid.UUID) -> None:
    """Chamado depois que a conta de uma mesa fecha: se há fila, avisa a equipe
    (o atendente chama com um toque; não chamamos sozinhos porque a mesa
    ainda precisa ser limpa)."""
    ponto = await db.get(PontoAtendimento, ponto_id)
    if ponto is None or ponto.tipo != "mesa":
        return
    f = await proximo(db, loja_id)
    if f is None:
        return
    await publicar(
        loja_id,
        "fila.mesa_livre",
        ponto_id=ponto.id,
        mesa=ponto.identificador,
        fila_id=f.id,
        nome=f.nome,
        pessoas=f.pessoas,
    )


async def expirar_chamados(db: AsyncSession, loja: Loja, agora: datetime | None = None) -> int:
    """Chamados que não apareceram depois da tolerância passam a "não veio"."""
    c = config_fila(loja)
    agora = agora or datetime.now(UTC)
    limite = agora - timedelta(minutes=int(c["tolerancia_min"]) * 3)
    vencidos = list(
        await db.scalars(
            select(FilaEspera).where(
                FilaEspera.loja_id == loja.id,
                FilaEspera.status == "chamado",
                FilaEspera.chamado_em < limite,
            )
        )
    )
    for f in vencidos:
        f.status = "nao_veio"
        f.encerrado_em = agora
    # Quem ficou "aguardando" de um dia para o outro sai da fila.
    velhos = list(
        await db.scalars(
            select(FilaEspera).where(
                FilaEspera.loja_id == loja.id,
                FilaEspera.status == "aguardando",
                FilaEspera.criado_em < agora - timedelta(hours=12),
            )
        )
    )
    for f in velhos:
        f.status = "desistiu"
        f.encerrado_em = agora
    return len(vencidos) + len(velhos)


async def por_token(db: AsyncSession, token: str) -> tuple[FilaEspera, Loja]:
    if not 16 <= len(token) <= 64:
        raise ErroApi("nao_encontrado", "Lugar na fila não encontrado.", 404)
    linha = (
        await db.execute(
            select(FilaEspera, Loja)
            .join(Loja, Loja.id == FilaEspera.loja_id)
            .where(FilaEspera.token == token)
        )
    ).first()
    if linha is None:
        raise ErroApi("nao_encontrado", "Lugar na fila não encontrado.", 404)
    return linha[0], linha[1]


async def avisar(loja_id: uuid.UUID, f: FilaEspera) -> None:
    await publicar(loja_id, "fila.atualizada", fila_id=f.id, status=f.status)
