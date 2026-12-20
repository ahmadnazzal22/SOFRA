"""Focused tests for the WhatsApp outbox worker (no real WhatsApp server)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("SOFRA_WHATSAPP_SERVER_URL", "http://127.0.0.1:8090")
os.environ.setdefault(
    "SOFRA_WHATSAPP_INTERNAL_TOKEN", "test-token-12345678901234567890"
)

from app.services import whatsapp_outbox


def _new_db(monkeypatch: pytest.MonkeyPatch) -> Path:
    fd, name = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    path = Path(name)
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(path) + suffix)
        if p.exists():
            p.unlink()
    monkeypatch.setattr(whatsapp_outbox, "_DB_PATH", path)
    whatsapp_outbox.init_outbox()
    return path


def test_outbox_marks_sent(monkeypatch: pytest.MonkeyPatch) -> None:
    _new_db(monkeypatch)
    monkeypatch.setattr(whatsapp_outbox, "enqueue_text", lambda **kwargs: True)
    outbox_id = whatsapp_outbox.enqueue("text", {"recipient": "+1", "body": "hi"})
    with whatsapp_outbox._LOCK:
        conn = whatsapp_outbox._connect()
        rows = conn.execute("SELECT * FROM outbox").fetchall()
        conn.close()
    assert len(rows) == 1
    whatsapp_outbox._process_one(rows[0])
    with whatsapp_outbox._LOCK:
        conn = whatsapp_outbox._connect()
        row = conn.execute(
            "SELECT status FROM outbox WHERE id=?", (outbox_id,)
        ).fetchone()
        conn.close()
    assert row["status"] == "sent"


def test_outbox_retries_then_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    _new_db(monkeypatch)
    monkeypatch.setattr(whatsapp_outbox, "enqueue_text", lambda **kwargs: False)
    outbox_id = whatsapp_outbox.enqueue("text", {"recipient": "+1", "body": "hi"})
    for _ in range(5):
        with whatsapp_outbox._LOCK:
            conn = whatsapp_outbox._connect()
            row = conn.execute(
                "SELECT * FROM outbox WHERE id=?", (outbox_id,)
            ).fetchone()
            conn.close()
        whatsapp_outbox._process_one(row)
    with whatsapp_outbox._LOCK:
        conn = whatsapp_outbox._connect()
        row = conn.execute(
            "SELECT status, attempts FROM outbox WHERE id=?", (outbox_id,)
        ).fetchone()
        conn.close()
    assert row["status"] == "failed"
    assert row["attempts"] == 5