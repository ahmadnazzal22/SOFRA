"""Boundary tests for the real-send freshness guard.

The guard has to answer one question: was this pending message queued while the
service was in mock mode (must be held), or created after this worker came up (may be
sent)? These tests pin down timestamp storage, timezone handling, precision, the
equality boundary, worker restarts and clock changes.
"""

import sqlite3
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest


def _settings(tmp_path, **overrides):
    from app.config import Settings
    from app.storage import init_db

    settings = replace(
        Settings.from_environment(),
        db_path=tmp_path / "fresh.db",
        worker_enabled=False,
        **overrides,
    )
    init_db(settings.db_path)
    return settings


def _enqueue(settings, key: str, created_at: float | None = None) -> str:
    from app.services.message_service import enqueue_message

    msg_id = enqueue_message(
        settings, recipient="+962790000000", kind="text", payload={"body": "x"}, idempotency_key=key
    )["id"]
    if created_at is not None:
        conn = sqlite3.connect(str(settings.db_path))
        try:
            conn.execute("UPDATE messages SET created_at=? WHERE id=?", (created_at, msg_id))
            conn.commit()
        finally:
            conn.close()
    return msg_id


def _row(settings, msg_id):
    from app.storage import get_message

    return get_message(settings.db_path, msg_id)


class RecordingClient:
    def __init__(self):
        self.calls = 0

    async def send_text(self, recipient, body, preview_url=False):
        from app.waha_client import WahaSendResult

        self.calls += 1
        return WahaSendResult(waha_message_id=f"rec-{self.calls}")

    async def send_template(self, *args, **kwargs):
        from app.waha_client import WahaSendResult

        self.calls += 1
        return WahaSendResult(waha_message_id=f"rec-{self.calls}")


def _worker(settings, client=None):
    from app.worker import Worker

    return Worker(settings, client or RecordingClient())


# ------------------------------------------------------------------ storage fidelity


def test_created_at_round_trips_with_subsecond_precision(tmp_path):
    settings = _settings(tmp_path)
    stamp = 1_700_000_000.123456789
    msg_id = _enqueue(settings, "precision-1", created_at=stamp)

    stored = _row(settings, msg_id)["created_at"]
    assert abs(stored - stamp) < 1e-6, "REAL column must not truncate to seconds"
    assert stored % 1 != 0, "fractional seconds must survive storage"


def test_epoch_timestamps_are_timezone_independent(tmp_path):
    """Epoch seconds carry no zone: aware and naive representations of the same
    instant must produce the same stored value and the same guard verdict."""
    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)

    instant = datetime.now(UTC)
    aware_epoch = instant.timestamp()
    naive_local_epoch = instant.astimezone().replace(tzinfo=None).timestamp()
    assert aware_epoch == pytest.approx(naive_local_epoch)

    worker = _worker(settings)
    worker._started_at = aware_epoch - 1
    msg_id = _enqueue(settings, "tz-1", created_at=naive_local_epoch)
    assert worker.real_send_blocked_reason(_row(settings, msg_id)) is None


def test_utc_offset_conversion_does_not_flip_verdict(tmp_path):
    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    worker = _worker(settings)
    started = 1_700_000_000.0
    worker._started_at = started

    old = _enqueue(
        settings, "tz-old", created_at=(datetime.fromtimestamp(started, UTC) - timedelta(seconds=30)).timestamp()
    )
    new = _enqueue(
        settings, "tz-new", created_at=(datetime.fromtimestamp(started, UTC) + timedelta(seconds=30)).timestamp()
    )

    assert worker.real_send_blocked_reason(_row(settings, old)) == "stale_pending_message"
    assert worker.real_send_blocked_reason(_row(settings, new)) is None


# ----------------------------------------------------------------------- boundaries


def test_message_exactly_at_start_is_allowed(tmp_path):
    """Equality boundary: >= start is fresh by policy (snapshot still protects the
    backlog that existed before the worker)."""
    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    worker = _worker(settings)
    started = time.time()
    worker._started_at = started
    msg_id = _enqueue(settings, "edge-equal", created_at=started)
    assert worker.real_send_blocked_reason(_row(settings, msg_id)) is None


def test_one_microsecond_before_start_is_held(tmp_path):
    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    worker = _worker(settings)
    started = time.time()
    worker._started_at = started
    msg_id = _enqueue(settings, "edge-before", created_at=started - 0.000001)
    assert worker.real_send_blocked_reason(_row(settings, msg_id)) == "stale_pending_message"


def test_one_microsecond_after_start_is_allowed(tmp_path):
    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    worker = _worker(settings)
    started = time.time()
    worker._started_at = started
    msg_id = _enqueue(settings, "edge-after", created_at=started + 0.000001)
    assert worker.real_send_blocked_reason(_row(settings, msg_id)) is None


def test_backlog_snapshot_holds_message_even_with_newer_timestamp(tmp_path):
    """A message that existed before the worker is held by id, whatever its clock."""
    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    msg_id = _enqueue(settings, "snapshot-1")
    worker = _worker(settings)
    assert msg_id in worker._backlog_ids

    conn = sqlite3.connect(str(settings.db_path))
    try:
        conn.execute("UPDATE messages SET created_at=? WHERE id=?", (time.time() + 3600, msg_id))
        conn.commit()
    finally:
        conn.close()
    assert worker.real_send_blocked_reason(_row(settings, msg_id)) == "stale_backlog_message"


def test_new_message_after_start_is_not_held(tmp_path):
    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    worker = _worker(settings)
    msg_id = _enqueue(settings, "fresh-after-start")
    assert msg_id not in worker._backlog_ids
    assert worker.real_send_blocked_reason(_row(settings, msg_id)) is None


def test_worker_restart_keeps_old_backlog_held(tmp_path):
    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    msg_id = _enqueue(settings, "restart-held")
    _worker(settings)  # first worker runs, message is held

    second = _worker(settings)  # simulated restart: new snapshot from the same outbox
    assert second.real_send_blocked_reason(_row(settings, msg_id)) == "stale_backlog_message"

    fresh = _enqueue(settings, "restart-fresh")
    assert second.real_send_blocked_reason(_row(settings, fresh)) is None


def test_transient_failure_in_this_process_is_retried(tmp_path):
    """A message created by this process that fails once must stay eligible."""
    settings = _settings(tmp_path, mock_meta=True)
    worker = _worker(settings)
    msg_id = _enqueue(settings, "transient-1")

    from app.storage import update_message

    update_message(settings.db_path, msg_id, status="failed", attempts=1, next_attempt_at=0)
    assert worker.real_send_blocked_reason(_row(settings, msg_id)) is None


def test_clock_moved_backwards_fails_closed(tmp_path, monkeypatch):
    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    worker = _worker(settings)
    started = time.time()
    worker._started_at = started
    msg_id = _enqueue(settings, "clock-back", created_at=started + 5)

    monkeypatch.setattr("app.worker.time.time", lambda: started - 600)
    assert worker.real_send_blocked_reason(_row(settings, msg_id)) == "wall_clock_moved_backwards"


# ------------------------------------------------------------- end-to-end send paths


def test_stale_message_is_not_claimed_or_mutated(tmp_path):
    import asyncio

    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    msg_id = _enqueue(settings, "hold-me")
    conn = sqlite3.connect(str(settings.db_path))
    try:
        conn.execute("UPDATE messages SET created_at=? WHERE id=?", (time.time() - 3600, msg_id))
        conn.commit()
    finally:
        conn.close()

    before = _row(settings, msg_id)
    client = RecordingClient()
    worker = _worker(settings, client)
    asyncio.run(worker._process_batch())

    assert client.calls == 0
    row = _row(settings, msg_id)
    assert row["status"] == "queued"
    assert row["attempts"] == 0
    assert row["updated_at"] == before["updated_at"], "a held message must not be touched"


def test_fresh_message_is_sent_exactly_once(tmp_path):
    import asyncio

    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    client = RecordingClient()
    worker = _worker(settings, client)
    msg_id = _enqueue(settings, "send-me")

    asyncio.run(worker._process_batch())
    asyncio.run(worker._process_batch())

    assert client.calls == 1
    assert _row(settings, msg_id)["status"] == "sent"


def test_held_backlog_cannot_starve_new_messages(tmp_path):
    """25 held rows must not block the fresh one from being sent in the same batch."""
    import asyncio

    settings = _settings(tmp_path, mock_meta=False, real_send_enabled=True)
    held = [_enqueue(settings, f"backlog-{i}") for i in range(25)]

    client = RecordingClient()
    worker = _worker(settings, client)
    assert set(held) <= worker._backlog_ids

    fresh = _enqueue(settings, "fresh-behind-backlog")
    asyncio.run(worker._process_batch())

    assert client.calls == 1
    assert _row(settings, fresh)["status"] == "sent"
    for msg_id in held:
        row = _row(settings, msg_id)
        assert row["status"] == "queued" and row["attempts"] == 0


def test_mock_mode_sends_even_ancient_messages(tmp_path):
    """Mock performs no network call, so the guard is intentionally inert."""
    import asyncio

    settings = _settings(tmp_path, mock_meta=True, real_send_enabled=False)
    msg_id = _enqueue(settings, "old-mock")
    conn = sqlite3.connect(str(settings.db_path))
    try:
        conn.execute("UPDATE messages SET created_at=? WHERE id=?", (time.time() - 86_400, msg_id))
        conn.commit()
    finally:
        conn.close()

    client = RecordingClient()
    worker = _worker(settings, client)
    asyncio.run(worker._process_batch())

    assert client.calls == 1
    assert _row(settings, msg_id)["status"] == "sent"
