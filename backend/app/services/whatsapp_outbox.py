from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from app.services.whatsapp_server_client import enqueue_template, enqueue_text

logger = logging.getLogger(__name__)

# Module-level so tests (and operators) can point the outbox at a temp/absolute
# path without reloading the module.
_DB_PATH = Path(os.getenv("SOFRA_WHATSAPP_OUTBOX_DB_PATH", "./data/whatsapp_outbox.db"))

_LOCK = threading.RLock()
_STOP = threading.Event()
_THREAD: threading.Thread | None = None
MAX_ATTEMPTS = 5


def _connect() -> sqlite3.Connection:
    _DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(_DB_PATH), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS outbox (
            id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt_at REAL NOT NULL,
            created_at REAL NOT NULL,
            dedupe_key TEXT
        )
        """
    )
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(outbox)")}
    if "dedupe_key" not in columns:
        # Older outbox files predate deduplication.
        conn.execute("ALTER TABLE outbox ADD COLUMN dedupe_key TEXT")
    # Partial unique index: messages without an idempotency key are not deduped,
    # while a keyed message can exist at most once.
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_outbox_dedupe "
        "ON outbox(dedupe_key) WHERE dedupe_key IS NOT NULL"
    )


def init_outbox() -> None:
    with _LOCK:
        conn = _connect()
        try:
            _ensure_schema(conn)
            conn.commit()
        finally:
            conn.close()


def enqueue(kind: str, payload: dict[str, Any]) -> str:
    """Insert a message once.

    ``payload["idempotency_key"]`` (when present) is stored as ``dedupe_key``;
    a repeated enqueue returns the existing row instead of creating a second
    message, so a retried request cannot send the same notification twice.
    """

    init_outbox()
    dedupe_key = payload.get("idempotency_key") or None
    if dedupe_key is not None:
        dedupe_key = str(dedupe_key)
    outbox_id = str(uuid.uuid4())
    now = time.time()
    with _LOCK:
        conn = _connect()
        try:
            if dedupe_key is not None:
                existing = conn.execute(
                    "SELECT id FROM outbox WHERE dedupe_key = ?", (dedupe_key,)
                ).fetchone()
                if existing is not None:
                    return str(existing["id"])
            try:
                conn.execute(
                    "INSERT INTO outbox (id, kind, payload_json, status, attempts, "
                    "next_attempt_at, created_at, dedupe_key) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (
                        outbox_id,
                        kind,
                        json.dumps(payload, ensure_ascii=False),
                        "pending",
                        0,
                        now,
                        now,
                        dedupe_key,
                    ),
                )
            except sqlite3.IntegrityError:
                # Concurrent enqueue of the same key won the race.
                row = conn.execute(
                    "SELECT id FROM outbox WHERE dedupe_key = ?", (dedupe_key,)
                ).fetchone()
                if row is None:
                    raise
                return str(row["id"])
            conn.commit()
        finally:
            conn.close()
    return outbox_id


def _process_one(row: sqlite3.Row) -> None:
    payload = json.loads(row["payload_json"])
    ok = False
    if row["kind"] == "text":
        ok = enqueue_text(**payload)
    elif row["kind"] == "template":
        ok = enqueue_template(**payload)
    attempts = row["attempts"] + 1
    with _LOCK:
        conn = _connect()
        try:
            if ok:
                conn.execute(
                    "UPDATE outbox SET status='sent', attempts=? WHERE id=?",
                    (attempts, row["id"]),
                )
            elif attempts >= MAX_ATTEMPTS:
                # Dead letter: the row is kept for inspection, never retried.
                conn.execute(
                    "UPDATE outbox SET status='failed', attempts=? WHERE id=?",
                    (attempts, row["id"]),
                )
                logger.error(
                    "notification %s moved to the dead-letter state after %d attempts",
                    row["id"],
                    attempts,
                )
            else:
                delay = min(2**attempts, 300)
                conn.execute(
                    "UPDATE outbox SET status='pending', attempts=?, "
                    "next_attempt_at=? WHERE id=?",
                    (attempts, time.time() + delay, row["id"]),
                )
            conn.commit()
        finally:
            conn.close()


def _worker_loop() -> None:
    while not _STOP.is_set():
        if os.getenv("SOFRA_WHATSAPP_OUTBOX_ENABLED", "false").lower() not in {
            "1",
            "true",
            "yes",
            "on",
        }:
            time.sleep(2)
            continue
        try:
            init_outbox()
            with _LOCK:
                conn = _connect()
                try:
                    rows = conn.execute(
                        "SELECT * FROM outbox WHERE status='pending' "
                        "AND next_attempt_at <= ? LIMIT 20",
                        (time.time(),),
                    ).fetchall()
                finally:
                    conn.close()
            for row in rows:
                _process_one(row)
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("whatsapp outbox worker failed: %s", exc)
        time.sleep(2)


def start_worker() -> None:
    global _THREAD
    if _THREAD is not None and _THREAD.is_alive():
        return
    _STOP.clear()
    _THREAD = threading.Thread(target=_worker_loop, name="wa-outbox", daemon=True)
    _THREAD.start()


def stop_worker() -> None:
    _STOP.set()
    if _THREAD is not None:
        _THREAD.join(timeout=5)
