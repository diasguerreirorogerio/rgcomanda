"""Pedido online agendado: o cliente escolhe o dia e a hora de retirar ou receber.

Só valem horários oferecidos pela loja (de 30 em 30 min), com a loja aberta na
hora marcada e também na hora de começar o preparo. O pedido espera fora da fila
da cozinha até `preparar_em` (hora marcada menos o tempo da modalidade).
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.erros import ErroApi
from app.models import Loja, Sessao
from app.services.horarios import aberta_em

INTERVALO = timedelta(minutes=30)


def _config(loja: Loja) -> dict[str, Any]:
    from app.services.online import config_online

    return config_online(loja)


def antecedencia(loja: Loja, modalidade: str) -> timedelta:
    c = _config(loja)
    chave = "tempo_entrega_min" if modalidade == "entrega" else "tempo_retirada_min"
    return timedelta(minutes=int(c[chave]))


def horarios(
    loja: Loja, modalidade: str, agora: datetime | None = None
) -> list[tuple[date, list[datetime]]]:
    """Horários livres por dia (UTC), de hoje até `agendamento_dias` à frente."""
    from app.services.operacao import pausa_ate

    c = _config(loja)
    if not (c["ativo"] and c["agendamento"] and c.get(modalidade)):
        return []
    agora = agora or datetime.now(UTC)
    preparo = antecedencia(loja, modalidade)
    # Com a cozinha pausada, o preparo só pode começar depois da pausa.
    livre = max(agora, pausa_ate(loja) or agora)
    fuso = ZoneInfo(loja.fuso)
    hoje = agora.astimezone(fuso).date()
    saida = []
    for n in range(int(c["agendamento_dias"]) + 1):
        dia = hoje + timedelta(days=n)
        vagas = []
        hora = datetime.combine(dia, time.min)
        while hora.date() == dia:
            quando = hora.replace(tzinfo=fuso).astimezone(UTC)
            inicio = quando - preparo
            if inicio >= livre and aberta_em(loja, quando) and aberta_em(loja, inicio):
                vagas.append(quando)
            hora += INTERVALO
        if vagas:
            saida.append((dia, vagas))
    return saida


def validar(loja: Loja, modalidade: str, quando: datetime) -> dict[str, str]:
    """Confere a hora pedida e devolve o que fica guardado na conta."""
    if not _config(loja)["agendamento"]:
        raise ErroApi("agendamento_desligado", "Esta loja não aceita pedido agendado.", 409)
    quando = quando.astimezone(UTC)
    if not any(quando in vagas for _, vagas in horarios(loja, modalidade)):
        raise ErroApi(
            "horario_indisponivel",
            "Este horário não está mais disponível. Escolha outro.",
            409,
        )
    return {
        "agendado_para": quando.isoformat(),
        "preparar_em": (quando - antecedencia(loja, modalidade)).isoformat(),
    }


def agendado(sessao: Sessao) -> bool:
    return bool((sessao.entrega or {}).get("agendado_para"))
