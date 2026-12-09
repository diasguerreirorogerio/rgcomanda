from app.redis import get_redis
from app.worker import WorkerSettings, conciliar_pix, expirar_sessoes, heartbeat, ping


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
    assert len(WorkerSettings.cron_jobs) == 3
    pix = next(c for c in WorkerSettings.cron_jobs if c.coroutine is conciliar_pix)
    assert pix.minute == set(range(0, 60, 2))  # a cada 2 minutos
