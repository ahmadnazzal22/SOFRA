"""Crash-consistency tests for webhook processing.

These do NOT simulate failure with exceptions: the work is performed in a separate
OS process that calls ``os._exit`` (no unwinding, no rollback code, no atexit) at a
specific point, exactly like a SIGKILL or a power loss. What survives is whatever
SQLite actually committed.
"""

import json
import os
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]

HARNESS = r"""
import os, sys
sys.path.insert(0, os.getcwd())
from pathlib import Path

from app.storage import _connect, process_webhook_event

db = Path(os.environ["SOFRA_TEST_DB"])
stage = os.environ["SOFRA_TEST_STAGE"]
event_id = os.environ["SOFRA_TEST_EVENT"]

def bump(conn):
    conn.execute("UPDATE crash_probe SET counter = counter + 1")
    if stage == "during_apply":
        os._exit(17)

if stage == "before_apply":
    conn = _connect(db)
    conn.isolation_level = None
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "INSERT INTO webhook_events (event_id, event_type, payload_json, received_at, status)"
        " VALUES (?,?,?,?,?)",
        (event_id, "test", "{}", 1.0, "processing"),
    )
    os._exit(17)

process_webhook_event(db, event_id, "test", {"n": 1}, apply=bump)

if stage == "after_commit":
    os._exit(0)
"""


@pytest.fixture
def db(tmp_path):
    from app.storage import _connect, init_db

    path = tmp_path / "crash.db"
    init_db(path)
    conn = _connect(path)
    try:
        conn.execute("CREATE TABLE crash_probe (counter INTEGER NOT NULL)")
        conn.execute("INSERT INTO crash_probe VALUES (0)")
        conn.commit()
    finally:
        conn.close()
    return path


def _probe(db_path: Path) -> int:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute("SELECT counter FROM crash_probe").fetchone()[0]
    finally:
        conn.close()


def _event_row(db_path: Path, event_id: str):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(
            "SELECT event_id, status, processed_at FROM webhook_events WHERE event_id=?", (event_id,)
        ).fetchone()
    finally:
        conn.close()


def _run_crash(db_path: Path, stage: str, event_id: str = "evt-crash") -> int:
    env = {
        **os.environ,
        "SOFRA_TEST_DB": str(db_path),
        "SOFRA_TEST_STAGE": stage,
        "SOFRA_TEST_EVENT": event_id,
    }
    proc = subprocess.run(
        [sys.executable, "-c", HARNESS],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        timeout=90,
        check=False,
    )
    return proc.returncode


def _bump(conn):
    conn.execute("UPDATE crash_probe SET counter = counter + 1")


def test_crash_before_apply_loses_nothing(db):
    """Killed between recording the event and applying it: nothing is committed."""
    assert _run_crash(db, "before_apply") == 17

    assert _event_row(db, "evt-crash") is None
    assert _probe(db) == 0

    from app.storage import pending_webhook_events, process_webhook_event

    assert process_webhook_event(db, "evt-crash", "test", {"n": 1}, apply=_bump) == "processed"
    assert _probe(db) == 1
    assert pending_webhook_events(db) == 0


def test_crash_during_apply_rolls_back_everything(db):
    """Killed mid-mutation: the mutation and the dedup row both disappear."""
    assert _run_crash(db, "during_apply") == 17

    assert _probe(db) == 0, "uncommitted mutation must not survive a hard kill"
    assert _event_row(db, "evt-crash") is None, "no half-written dedup row may remain"

    from app.storage import pending_webhook_events, process_webhook_event

    assert process_webhook_event(db, "evt-crash", "test", {"n": 1}, apply=_bump) == "processed"
    assert _probe(db) == 1
    assert pending_webhook_events(db) == 0


def test_crash_after_commit_keeps_exactly_one_effect(db):
    """Killed after commit: event is durable and a provider retry must not re-apply."""
    assert _run_crash(db, "after_commit") == 0

    row = _event_row(db, "evt-crash")
    assert row is not None and row["processed_at"] is not None
    assert _probe(db) == 1

    from app.storage import process_webhook_event

    assert process_webhook_event(db, "evt-crash", "test", {"n": 1}, apply=_bump) == "duplicate"
    assert _probe(db) == 1, "a retry must never apply the mutation twice"


def test_exception_rolls_back_and_stays_retryable(db):
    from app.storage import pending_webhook_events, process_webhook_event

    class Boom(Exception):
        pass

    def failing(conn):
        conn.execute("UPDATE crash_probe SET counter = counter + 1")
        raise Boom("storage failure")

    with pytest.raises(Boom):
        process_webhook_event(db, "evt-boom", "test", {"n": 1}, apply=failing)

    assert _probe(db) == 0
    assert _event_row(db, "evt-boom") is None
    assert pending_webhook_events(db) == 0

    assert process_webhook_event(db, "evt-boom", "test", {"n": 1}, apply=_bump) == "processed"
    assert _probe(db) == 1


def test_legacy_three_step_sequence_was_not_crash_safe(db):
    """Documents the defect this change fixes, using the old insert/apply/mark order.

    The old pipeline committed the dedup row, committed the mutation, then committed
    the processed mark. A crash before the last step left a row that blocked every
    later retry, so the event's effect was lost while the dedup row stayed forever.
    """
    from app.storage import insert_webhook_event, release_webhook_event

    event_id = "evt-legacy"
    assert insert_webhook_event(db, event_id, "test", {"n": 1}) is True
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("UPDATE crash_probe SET counter = counter + 1")
        conn.commit()
    finally:
        conn.close()
    # <-- process dies here: mutation committed, processed mark never written

    stuck = _event_row(db, event_id)
    assert stuck is not None and stuck["processed_at"] is None
    assert insert_webhook_event(db, event_id, "test", {"n": 1}) is False  # retry swallowed
    assert _probe(db) == 1

    # The atomic path refuses to be blocked by such a leftover: it takes the row over.
    from app.storage import process_webhook_event

    assert process_webhook_event(db, event_id, "test", {"n": 1}, apply=_bump) == "processed"
    assert _event_row(db, event_id)["processed_at"] is not None
    release_webhook_event(db, event_id)  # legacy helper must not delete processed rows
    assert _event_row(db, event_id) is not None


def test_concurrent_duplicates_across_processes_apply_once(db):
    """Four real processes deliver the same event; SQLite must serialise them."""
    env = {**os.environ, "SOFRA_TEST_DB": str(db), "SOFRA_TEST_EVENT": "evt-race"}
    script = r"""
import os, sys
sys.path.insert(0, os.getcwd())
from pathlib import Path
from app.storage import process_webhook_event

def bump(conn):
    conn.execute("UPDATE crash_probe SET counter = counter + 1")

print(process_webhook_event(Path(os.environ["SOFRA_TEST_DB"]), "evt-race", "test", {"n": 1}, apply=bump))
"""
    procs = [
        subprocess.Popen(
            [sys.executable, "-c", script],
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(4)
    ]
    outcomes = []
    for proc in procs:
        out, err = proc.communicate(timeout=90)
        assert proc.returncode == 0, err
        outcomes.append(out.strip())

    assert outcomes.count("processed") == 1, outcomes
    assert outcomes.count("duplicate") == 3, outcomes
    assert _probe(db) == 1, "the mutation must run exactly once"


def test_concurrent_http_deliveries_of_same_event(waha_client):
    """Same webhook POSTed from several threads: one apply, stable status."""
    import hashlib
    import hmac

    from app.storage import get_message

    settings, msg_id = _seed_sent(provider_id="race-http-1", key="race-http-1")
    body = {"event": "message.ack", "session": "default", "payload": {"id": "race-http-1", "ack": 2}}
    raw = json.dumps(body).encode()
    headers = {"X-Webhook-Hmac": hmac.new(b"waha-hmac-secret-123", raw, hashlib.sha512).hexdigest()}

    codes = []
    lock = threading.Lock()

    def deliver():
        resp = waha_client.post("/webhooks/whatsapp", content=raw, headers=headers)
        with lock:
            codes.append(resp.status_code)

    threads = [threading.Thread(target=deliver) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    assert codes == [200] * 6

    from app.storage import _connect, pending_webhook_events

    assert pending_webhook_events(settings.db_path) == 0
    conn = _connect(settings.db_path)
    try:
        rows = conn.execute(
            "SELECT COUNT(*) c FROM webhook_events WHERE event_id='waha-ack:race-http-1:2'"
        ).fetchone()["c"]
    finally:
        conn.close()
    assert rows == 1
    assert get_message(settings.db_path, msg_id)["status"] == "delivered"


def _seed_sent(provider_id: str, key: str):
    from app.config import Settings
    from app.services.message_service import enqueue_message
    from app.storage import update_message

    settings = Settings.from_environment()
    message = enqueue_message(
        settings, recipient="+962790000000", kind="text", payload={"body": "x"}, idempotency_key=key
    )
    update_message(settings.db_path, message["id"], status="sent", meta_message_id=provider_id)
    return settings, message["id"]
