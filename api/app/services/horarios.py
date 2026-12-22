"""Quando a loja está aberta.

- `horario_funcionamento`: a janela principal (vazio = sempre aberta).
- `horarios_extras`: outras janelas (ex.: sábado até mais tarde, jantar).
- `dias_especiais`: datas que fogem da regra (feriado fechado ou com outro
  horário). Vale o dia em que a janela começa: quem abriu às 18h na véspera
  termina o expediente às 2h mesmo que o feriado seja fechado.
"""

from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.models import Loja
from app.models.loja import CONFIG_PADRAO

DIAS_BUSCA = 60
Janela = tuple[time, time]


def _config(loja: Loja) -> dict[str, Any]:
    return {**CONFIG_PADRAO, **(loja.config or {})}


def dia_especial(cfg: dict[str, Any], dia: date) -> dict[str, Any] | None:
    iso = dia.isoformat()
    return next((d for d in cfg.get("dias_especiais") or [] if d.get("data") == iso), None)


def _janelas(cfg: dict[str, Any], dia: date) -> list[Janela] | None:
    """Janelas que começam neste dia. None = aberta o dia todo."""
    especial = dia_especial(cfg, dia)
    if especial is not None:
        if especial.get("fechado"):
            return []
        return [(time.fromisoformat(especial["inicio"]), time.fromisoformat(especial["fim"]))]
    principal = cfg.get("horario_funcionamento") or None
    if principal is None:
        return None
    return [
        (time.fromisoformat(h["inicio"]), time.fromisoformat(h["fim"]))
        for h in [principal, *(cfg.get("horarios_extras") or [])]
        if h.get("dias") is None or dia.weekday() in h["dias"]
    ]


def aberta_em(loja: Loja, quando: datetime) -> bool:
    cfg = _config(loja)
    agora = quando.astimezone(ZoneInfo(loja.fuso))
    hora = agora.time().replace(second=0, microsecond=0)
    hoje = _janelas(cfg, agora.date())
    if hoje is None:
        return True
    if any((i <= hora < f) if i < f else hora >= i for i, f in hoje):
        return True
    # Janela de ontem que atravessou a meia-noite.
    ontem = _janelas(cfg, agora.date() - timedelta(days=1)) or []
    return any(f < i and hora < f for i, f in ontem)


def proxima_abertura(loja: Loja, agora_utc: datetime | None = None) -> datetime | None:
    """Quando abre de novo (UTC); None se já está aberta ou não há previsão."""
    agora_utc = agora_utc or datetime.now(UTC)
    if aberta_em(loja, agora_utc):
        return None
    cfg = _config(loja)
    fuso = ZoneInfo(loja.fuso)
    agora = agora_utc.astimezone(fuso)
    for n in range(DIAS_BUSCA):
        dia = agora.date() + timedelta(days=n)
        janelas = _janelas(cfg, dia)
        inicios = [time.min] if janelas is None else sorted(i for i, _ in janelas)
        for inicio in inicios:
            abre = datetime.combine(dia, inicio, fuso)
            if abre > agora:
                return abre.astimezone(UTC)
    return None


def aviso_do_dia(loja: Loja, agora_utc: datetime | None = None) -> str | None:
    """Motivo do dia especial de hoje (ex.: "Natal"), para o cliente."""
    agora = (agora_utc or datetime.now(UTC)).astimezone(ZoneInfo(loja.fuso))
    especial = dia_especial(_config(loja), agora.date())
    return (especial.get("motivo") or None) if especial else None
