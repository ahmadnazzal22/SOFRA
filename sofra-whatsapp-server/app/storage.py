from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

_LOCK = threading.RLock()


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _connect_explicit(db_path: Path) -> sqlite3.Connection:
    """Connection with implicit BEGIN disabled so a CALLER controls the transaction."""
    conn = _connect(db_path)
    conn.isolation_level = None
    return conn


def init_db(db_path: Path) -> None:
    with _LOCK:
        conn = _connect(db_path)
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    idempotency_key TEXT UNIQUE,
                    correlation_id TEXT,
                    recipient TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    template_name TEXT,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 5,
                    next_attempt_at REAL NOT NULL,
                    meta_message_id TEXT,
                    error_code TEXT,
                    error_message TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_status_next ON messages(status, next_attempt_at);

                CREATE TABLE IF NOT EXISTS webhook_events (
                    event_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    received_at REAL NOT NULL,
                    processed_at REAL,
                    status TEXT NOT NULL DEFAULT 'received'
                );

                CREATE TABLE IF NOT EXISTS templates (
                    name TEXT NOT NULL,
                    language TEXT NOT NULL,
                    category TEXT NOT NULL,
                    body TEXT NOT NULL,
                    variables_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'draft',
                    meta_template_id TEXT,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (name, language)
                );

                CREATE TABLE IF NOT EXISTS dead_letters (
                    id TEXT PRIMARY KEY,
                    message_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS rate_limit_buckets (
                    client_key TEXT PRIMARY KEY,
                    window_start REAL NOT NULL,
                    count INTEGER NOT NULL
                );
                """
            )
            conn.commit()
        finally:
            conn.close()


def now() -> float:
    return time.time()


def claim_message(db_path: Path, message_id: str) -> bool:
    """Atomically claim a due message for processing. Returns True if claimed."""
    with _LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                """
                UPDATE messages
                SET status='sending', updated_at=?
                WHERE id=? AND status IN ('queued','failed')
                """,
                (time.time(), message_id),
            )
            conn.commit()
            return cur.rowcount > 0
        finally:
            conn.close()


def insert_message(db_path: Path, row: dict[str, Any]) -> None:
    with _LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO messages (id, idempotency_key, correlation_id, recipient, kind,
                    template_name, payload_json, status, attempts, max_attempts,
                    next_attempt_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["id"],
                    row.get("idempotency_key"),
                    row.get("correlation_id"),
                    row["recipient"],
                    row["kind"],
                    row.get("template_name"),
                    json.dumps(row["payload"], ensure_ascii=False),
                    row["status"],
                    row.get("attempts", 0),
                    row.get("max_attempts", 5),
                    row["next_attempt_at"],
                    row["created_at"],
                    row["updated_at"],
                ),
            )
            conn.commit()
        finally:
            conn.close()


def get_message_by_idempotency(db_path: Path, key: str) -> dict[str, Any] | None:
    with _LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute("SELECT * FROM messages WHERE idempotency_key=?", (key,))
            row = cur.fetchone()
            return _row_to_message(row) if row else None
        finally:
            conn.close()


def get_message(db_path: Path, message_id: str) -> dict[str, Any] | None:
    with _LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute("SELECT * FROM messages WHERE id=?", (message_id,))
            row = cur.fetchone()
            return _row_to_message(row) if row else None
        finally:
            conn.close()


def update_message(db_path: Path, message_id: str, **fields: Any) -> None:
    if not fields:
        return
    allowed = {
        "status",
        "attempts",
        "next_attempt_at",
        "meta_message_id",
        "error_code",
        "error_message",
        "updated_at",
        "payload_json",
    }
    sets = []
    values = []
    for key, value in fields.items():
        if key not in allowed:
            raise ValueError(f"Unsupported field {key}")
        sets.append(f"{key}=?")
        values.append(value)
    values.append(message_id)
    with _LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(f"UPDATE messages SET {', '.join(sets)} WHERE id=?", values)
            conn.commit()
        finally:
            conn.close()


def fetch_due_messages(
    db_path: Path, limit: int = 20, exclude_ids: set[str] | None = None
) -> list[dict[str, Any]]:
    """Due messages, optionally excluding ids the worker must not touch.

    Held backlog rows stay 'queued' and are ordered first, so without the exclusion
    they would permanently fill the batch window and starve genuinely new messages.
    Ids are bound in chunks to stay under SQLite's variable limit.
    """
    where = "status IN ('queued','failed') AND next_attempt_at <= ?"
    params: list[Any] = [time.time()]
    ids = sorted(exclude_ids or ())
    for start in range(0, len(ids), 400):
        chunk = ids[start : start + 400]
        where += f" AND id NOT IN ({','.join('?' * len(chunk))})"
        params.extend(chunk)
    params.append(limit)
    with _LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                f"""
                SELECT * FROM messages
                WHERE {where}
                ORDER BY created_at ASC
                LIMIT ?
                """,
                params,
            )
            return [_row_to_message(r) for r in cur.fetchall()]
        finally:
            conn.close()


def pending_message_ids(db_path: Path) -> set[str]:
    """Ids already waiting in the outbox; used as the real-send backlog snapshot."""
    with _LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                "SELECT id FROM messages WHERE status IN ('queued','failed')"
            ).fetchall()
            return {r["id"] for r in rows}
        finally:
            conn.close()


def list_messages(db_path: Path, limit: int = 50) -> list[dict[str, Any]]:
    with _LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute(
                "SELECT * FROM messages ORDER BY created_at DESC LIMIT ?", (limit,)
            )
            return [_row_to_message(r) for r in cur.fetchall()]
        finally:
            conn.close()


def insert_webhook_event(db_path: Path, event_id: str, event_type: str, payload: Any) -> bool:
    """Returns True if inserted (new), False if duplicate."""
    with _LOCK:
        conn = _connect(db_path)
        try:
            try:
                conn.execute(
                    "INSERT INTO webhook_events (event_id, event_type, payload_json, received_at, status) VALUES (?,?,?,?,?)",
                    (event_id, event_type, json.dumps(payload, ensure_ascii=False), time.time(), "received"),
                )
                conn.commit()
                return True
            except sqlite3.IntegrityError:
                return False
        finally:
            conn.close()


def process_webhook_event(
    db_path: Path,
    event_id: str,
    event_type: str,
    payload: Any,
    apply: Any = None,
) -> str:
    """Record, apply and mark a webhook event inside ONE SQLite transaction.

    Returns "processed" when this call did the work, "duplicate" when an earlier
    COMMITTED attempt already did. Because dedup, the state mutation and the
    processed mark commit together, a crash at any point leaves either nothing at all
    (a provider retry is processed normally) or a fully processed event. There is no
    window where the mutation is committed but the event still looks unprocessed, so
    no row can get stuck blocking retries forever.

    ``apply`` receives this transaction's connection; it must not open its own
    connection, otherwise it would deadlock on the write lock this transaction holds.
    """
    with _LOCK:
        conn = _connect_explicit(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT processed_at FROM webhook_events WHERE event_id=?", (event_id,)
            ).fetchone()
            if row is not None and row["processed_at"] is not None:
                conn.execute("ROLLBACK")
                return "duplicate"
            if row is None:
                conn.execute(
                    "INSERT INTO webhook_events (event_id, event_type, payload_json, received_at, status) "
                    "VALUES (?,?,?,?,?)",
                    (event_id, event_type, json.dumps(payload, ensure_ascii=False), time.time(), "processing"),
                )
            else:
                # Leftover from a crashed pre-atomic build or an interrupted earlier
                # version: take it over, the mutation is idempotent.
                conn.execute(
                    "UPDATE webhook_events SET event_type=?, payload_json=?, status='processing' WHERE event_id=?",
                    (event_type, json.dumps(payload, ensure_ascii=False), event_id),
                )
            if apply is not None:
                apply(conn)
            conn.execute(
                "UPDATE webhook_events SET processed_at=?, status='processed' WHERE event_id=?",
                (time.time(), event_id),
            )
            conn.execute("COMMIT")
            return "processed"
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()


def pending_webhook_events(db_path: Path) -> int:
    """Unprocessed dedup rows. Must stay 0: they would silently swallow retries."""
    with _LOCK:
        conn = _connect(db_path)
        try:
            return conn.execute(
                "SELECT COUNT(*) AS c FROM webhook_events WHERE processed_at IS NULL"
            ).fetchone()["c"]
        finally:
            conn.close()


def release_webhook_event(db_path: Path, event_id: str) -> None:
    """Drop a dedup placeholder when processing failed, so a provider retry is handled.

    The row is only removed if it was never marked processed, which keeps a replayed
    already-processed event deduplicated while making a failed attempt retryable.
    """
    with _LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                "DELETE FROM webhook_events WHERE event_id=? AND processed_at IS NULL",
                (event_id,),
            )
            conn.commit()
        finally:
            conn.close()


def mark_webhook_processed(db_path: Path, event_id: str, status: str = "processed") -> None:
    with _LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                "UPDATE webhook_events SET processed_at=?, status=? WHERE event_id=?",
                (time.time(), status, event_id),
            )
            conn.commit()
        finally:
            conn.close()


def upsert_template(db_path: Path, template: dict[str, Any]) -> None:
    with _LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                """
                INSERT INTO templates (name, language, category, body, variables_json, status, meta_template_id, updated_at)
                VALUES (?,?,?,?,?,?,?,?)
                ON CONFLICT(name, language) DO UPDATE SET
                    category=excluded.category,
                    body=excluded.body,
                    variables_json=excluded.variables_json,
                    status=excluded.status,
                    meta_template_id=excluded.meta_template_id,
                    updated_at=excluded.updated_at
                """,
                (
                    template["name"],
                    template["language"],
                    template["category"],
                    template["body"],
                    json.dumps(template.get("variables", []), ensure_ascii=False),
                    template.get("status", "draft"),
                    template.get("meta_template_id"),
                    time.time(),
                ),
            )
            conn.commit()
        finally:
            conn.close()


def list_templates(db_path: Path) -> list[dict[str, Any]]:
    with _LOCK:
        conn = _connect(db_path)
        try:
            cur = conn.execute("SELECT * FROM templates ORDER BY name, language")
            rows = []
            for r in cur.fetchall():
                rows.append(
                    {
                        "name": r["name"],
                        "language": r["language"],
                        "category": r["category"],
                        "body": r["body"],
                        "variables": json.loads(r["variables_json"] or "[]"),
                        "status": r["status"],
                        "meta_template_id": r["meta_template_id"],
                        "updated_at": r["updated_at"],
                    }
                )
            return rows
        finally:
            conn.close()


def insert_dead_letter(db_path: Path, message_id: str, reason: str, payload: Any) -> None:
    import uuid

    with _LOCK:
        conn = _connect(db_path)
        try:
            conn.execute(
                "INSERT INTO dead_letters (id, message_id, reason, payload_json, created_at) VALUES (?,?,?,?,?)",
                (str(uuid.uuid4()), message_id, reason, json.dumps(payload, ensure_ascii=False), time.time()),
            )
            conn.commit()
        finally:
            conn.close()


def _row_to_message(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "idempotency_key": row["idempotency_key"],
        "correlation_id": row["correlation_id"],
        "recipient": row["recipient"],
        "kind": row["kind"],
        "template_name": row["template_name"],
        "payload": json.loads(row["payload_json"]),
        "status": row["status"],
        "attempts": row["attempts"],
        "max_attempts": row["max_attempts"],
        "next_attempt_at": row["next_attempt_at"],
        "meta_message_id": row["meta_message_id"],
        "error_code": row["error_code"],
        "error_message": row["error_message"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


# Forward-only ordering so replayed or out-of-order provider events cannot move a
# message back to an earlier state. "failed" is accepted only while the message has
# not yet been confirmed by the recipient (queued/sending/sent); a genuine failure is
# recorded, but a late "failed" can no longer overwrite delivered/read.
_STATUS_RANK = {
    "queued": 0,
    "sending": 1,
    "failed": 1,
    "sent": 2,
    "delivered": 3,
    "read": 4,
    "dead_letter": 5,
}


def waha_message_identity(message: dict[str, Any]) -> str:
    """Stable identity for a WAHA message, including when the provider id is absent.

    Only the inner message is hashed, so envelope-only differences between
    ``message`` and ``message.any`` cannot produce two different identities.
    """
    message_id = str(message.get("id") or "")
    if message_id:
        return message_id
    canonical = json.dumps(message, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _inbound_recipient(message: dict[str, Any], session: Any) -> str:
    """Best-effort participant/chat id for the NOT NULL recipient column."""
    raw = (
        message.get("from")
        or message.get("chatId")
        or message.get("to")
        or message.get("participant")
        or session
    )
    value = str(raw or "").strip()
    if not value:
        return "unknown"
    for suffix in ("@c.us", "@s.whatsapp.net", "@lid", "@g.us"):
        if value.endswith(suffix):
            value = value[: -len(suffix)]
            break
    if value.isdigit():
        return f"+{value}"
    return value


def apply_inbound_message(
    conn: sqlite3.Connection,
    *,
    provider_id: str,
    message: dict[str, Any],
    session: Any = None,
    event_name: str = "message",
) -> None:
    """Store an inbound WAHA message on the CALLER's connection/transaction.

    The row uses the existing messages table and message row shape. kind='inbound'
    and status='received' deliberately keep it out of the outbound worker queue;
    meta_message_id stays NULL so provider ack callbacks cannot mutate it. The
    provider message id (or a canonical hash when absent) is the idempotency key,
    so replayed webhooks cannot create a second message row.
    """
    identity = str(provider_id or waha_message_identity(message))
    row_id = f"waha-inbound:{identity}"
    now_ts = time.time()
    payload = {
        "direction": "inbound",
        "provider": "waha",
        "event": event_name,
        "session": session,
        "message": message,
    }
    conn.execute(
        """
        INSERT INTO messages (
            id, idempotency_key, correlation_id, recipient, kind, template_name,
            payload_json, status, attempts, max_attempts, next_attempt_at,
            meta_message_id, error_code, error_message, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO NOTHING
        """,
        (
            row_id,
            f"waha-inbound:{identity}",
            str(provider_id or identity),
            _inbound_recipient(message, session),
            "inbound",
            None,
            json.dumps(payload, ensure_ascii=False),
            "received",
            0,
            5,
            now_ts,
            None,
            None,
            None,
            now_ts,
            now_ts,
        ),
    )


def apply_status_update(conn: sqlite3.Connection, meta_message_id: str, status: str) -> bool:
    """Forward-only status update on the CALLER's connection/transaction (no commit)."""
    new_rank = _STATUS_RANK.get(status, 0)
    cur = conn.execute(
        """
        UPDATE messages SET status=?, updated_at=?
        WHERE meta_message_id=?
          AND status <> ?
          AND CASE
                WHEN ? = 'failed' THEN
                  CASE status
                    WHEN 'queued' THEN 1
                    WHEN 'sending' THEN 1
                    WHEN 'failed' THEN 1
                    WHEN 'sent' THEN 1
                    ELSE 0
                  END
                ELSE
                  CASE WHEN ? >= CASE status
                      WHEN 'queued' THEN 0
                      WHEN 'sending' THEN 1
                      WHEN 'failed' THEN 1
                      WHEN 'sent' THEN 2
                      WHEN 'delivered' THEN 3
                      WHEN 'read' THEN 4
                      WHEN 'dead_letter' THEN 5
                      ELSE 0
                    END THEN 1 ELSE 0
                  END
              END = 1
        """,
        (
            status,
            time.time(),
            meta_message_id,
            status,
            status,
            new_rank,
        ),
    )
    return cur.rowcount > 0


def update_message_status_by_meta_id(db_path: Path, meta_message_id: str, status: str) -> bool:
    with _LOCK:
        conn = _connect(db_path)
        try:
            changed = apply_status_update(conn, meta_message_id, status)
            conn.commit()
            return changed
        finally:
            conn.close()


def stats(db_path: Path) -> dict[str, Any]:
    with _LOCK:
        conn = _connect(db_path)
        try:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS c FROM messages GROUP BY status"
            ).fetchall()
            counts = {r["status"]: r["c"] for r in rows}
            dl = conn.execute("SELECT COUNT(*) AS c FROM dead_letters").fetchone()["c"]
            wh = conn.execute("SELECT COUNT(*) AS c FROM webhook_events").fetchone()["c"]
            pending = conn.execute(
                "SELECT COUNT(*) AS c FROM webhook_events WHERE processed_at IS NULL"
            ).fetchone()["c"]
            return {
                "messages": counts,
                "dead_letters": dl,
                "webhook_events": wh,
                "webhook_pending": pending,
            }
        finally:
            conn.close()