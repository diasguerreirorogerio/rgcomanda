from app.redis import get_redis
from app.worker import (
    WorkerSettings,
    cobrar_assinaturas,
    conciliar_faturas,
    conciliar_pix,
    expirar_cashback,
    expirar_sessoes,
    heartbeat,
    ping,
)


async def test_ping() -> None:
    assert await ping({}) == "pong"


async def test_heartbeat_grava_no_redis() -> None:
    r = get_redis()
    await heartbeat({"redis": r})
    assert await r.get("rgcomanda:worker:heartbeat") == "1"
    assert await r.ttl("rgcomanda:worker:heartbeat") > 0


def test_worker_registra_jobs() -> None:
    assert ping in WorkerSettings.functions
    assert expirar_sessoes in WorkerSettings.functions
    assert conciliar_pix in WorkerSettings.functions
    nomes = {c.coroutine.__name__ for c in WorkerSettings.cron_jobs}
    assert {"emitir_nfce", "enviar_whatsapp"} <= nomes
    assert any(c.coroutine is expirar_cashback for c in WorkerSettings.cron_jobs)
    cobrar = next(c for c in WorkerSettings.cron_jobs if c.coroutine is cobrar_assinaturas)
    assert cobrar.hour == {9, 21} and cobrar.minute == 20  # 06h20 e 18h20 em Brasília
    assert any(c.coroutine is conciliar_faturas for c in WorkerSettings.cron_jobs)
    pix = next(c for c in WorkerSettings.cron_jobs if c.coroutine is conciliar_pix)
    assert pix.minute == set(range(0, 60, 2))  # a cada 2 minutos


async def test_job_de_cobranca_roda_sem_configuracao() -> None:
    assert await cobrar_assinaturas({}) == {"faturas": 0, "bloqueadas": 0, "liberadas": 0}
    assert await conciliar_faturas({}) == 0


def test_worker_registra_jobs_novos() -> None:
    nomes = {c.coroutine.__name__ for c in WorkerSettings.cron_jobs}
    assert {
        "receber_delivery",
        "responder_telegram",
        "avisar_validades",
        "expirar_fila",
        "conciliar_vales",
        "expirar_vales",
    } <= nomes
