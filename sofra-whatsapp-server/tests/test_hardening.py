import asyncio
from pathlib import Path

from app.config import Settings
from app.meta_client import MetaApiError, MetaClient
from app.storage import get_message, init_db
from app.worker import Worker

AUTH = {"Authorization": "Bearer test-internal-token-1234567890"}


def test_restart_recovery_persists_messages(tmp_path, monkeypatch):
    db = tmp_path / "restart.db"
    monkeypatch.setenv("SOFRA_WHATSAPP_DB_PATH", str(db))
    settings = Settings.from_environment()
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(settings.db_path) + suffix)
        if p.exists():
            p.unlink()
    init_db(settings.db_path)
    from app.storage import insert_message, now

    msg_id = "msg-restart-1"
    insert_message(
        settings.db_path,
        {
            "id": msg_id,
            "recipient": "+962790000000",
            "kind": "text",
            "payload": {"body": "hi"},
            "status": "queued",
            "next_attempt_at": now(),
            "created_at": now(),
            "updated_at": now(),
        },
    )
    # Simulate restart: re-open DB and fetch
    settings2 = Settings.from_environment()
    from app.storage import get_message as gm

    row = gm(settings2.db_path, msg_id)
    assert row is not None
    assert row["status"] == "queued"


def test_dead_letter_on_non_retryable_error(monkeypatch):


    settings = Settings.from_environment()
    # disable worker auto-run
    monkeypatch.setenv("SOFRA_WHATSAPP_WORKER_ENABLED", "false")
    from app.storage import init_db

    for suffix in ("", "-wal", "-shm"):
        p = Path(str(settings.db_path) + suffix)
        if p.exists():
            p.unlink()
    init_db(settings.db_path)

    # enqueue
    from app.services.message_service import enqueue_message

    message = enqueue_message(settings, recipient="+962790000000", kind="text", payload={"body": "x"}, idempotency_key="dl-1")
    msg_id = message["id"]

    # monkeypatch meta client to raise 400
    class FailingClient(MetaClient):
        async def send_text(self, recipient, body, preview_url=False):
            raise MetaApiError(400, "bad request", None)

    worker = Worker(settings, FailingClient(settings))
    asyncio.run(worker._process_batch())
    row = get_message(settings.db_path, msg_id)
    assert row["status"] == "dead_letter"


def test_retry_after_respected(monkeypatch):
    settings = Settings.from_environment()
    from app.storage import init_db

    for suffix in ("", "-wal", "-shm"):
        p = Path(str(settings.db_path) + suffix)
        if p.exists():
            p.unlink()
    init_db(settings.db_path)
    from app.services.message_service import enqueue_message

    message = enqueue_message(settings, recipient="+962790000000", kind="text", payload={"body": "x"}, idempotency_key="ra-1")
    msg_id = message["id"]

    class RateLimitedClient(MetaClient):
        async def send_text(self, recipient, body, preview_url=False):
            raise MetaApiError(429, "rate limited", retry_after=10.0)

    worker = Worker(settings, RateLimitedClient(settings))
    asyncio.run(worker._process_batch())

    row = get_message(settings.db_path, msg_id)
    assert row["status"] == "failed"
    assert row["attempts"] == 1
    # next_attempt_at should be ~10s later
    assert row["next_attempt_at"] > row["created_at"]


def test_concurrent_idempotency(monkeypatch):
    import concurrent.futures

    settings = Settings.from_environment()
    from app.storage import init_db

    for suffix in ("", "-wal", "-shm"):
        p = Path(str(settings.db_path) + suffix)
        if p.exists():
            p.unlink()
    init_db(settings.db_path)
    from app.services.message_service import enqueue_message

    def worker_fn(i):
        return enqueue_message(
            settings,
            recipient="+962790000000",
            kind="text",
            payload={"body": "x"},
            idempotency_key="concurrent-key",
        )["id"]

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        ids = list(ex.map(worker_fn, range(8)))
    assert len(set(ids)) == 1