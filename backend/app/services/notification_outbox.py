"""Durable, transactional notification outbox.

The intent is inserted with the caller's own ``Session``: it is committed with
the order change or rolled back with it. A separate worker claims rows with
``FOR UPDATE SKIP LOCKED``, sends them through the channel provider, and records
the outcome. A worker that dies mid-send leaves the row in ``processing`` with
``locked_at``; after ``LOCK_TIMEOUT`` another worker reclaims it.

Guarantees and their limits, stated plainly:

* no notification for a rolled-back change (the row disappears with it);
* exactly one row per ``dedupe_key`` (unique constraint + ON CONFLICT DO NOTHING);
* no two workers send the same row concurrently (row locks + skip locked);
* at-least-once, not exactly-once: if the provider accepted a message but the
  process died before ``sent`` was committed, the row is retried and the
  provider may receive it twice. The dedupe key is forwarded to the WhatsApp
  server so it can suppress the duplicate.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import and_, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.notifications import NotificationOutbox

logger = logging.getLogger(__name__)

CHANNELS = ("whatsapp", "push")
MAX_ATTEMPTS = 5
LOCK_TIMEOUT = timedelta(minutes=5)
BACKOFF_BASE_SECONDS = 5
BACKOFF_CAP_SECONDS = 300
_WORKER_ID = f"worker-{os.getpid()}"

_STOP = threading.Event()
_THREAD: threading.Thread | None = None


@dataclass(frozen=True)
class Provider:
    is_enabled: Callable[[], bool]
    send: Callable[[NotificationOutbox], tuple[bool, str | None, str | None]]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue_notification(
    session: Session,
    *,
    channel: str,
    event_type: str,
    destination: str,
    dedupe_key: str,
    payload: dict[str, Any] | None = None,
    order_id: uuid.UUID | None = None,
    available_at: datetime | None = None,
) -> NotificationOutbox:
    """Insert the intent in the caller's transaction (idempotent by dedupe key).

    The row is flushed, not committed: the caller's transaction owns it. If the
    insert fails the business change fails too, which is the point — an order
    must not be committed without its notification intent.
    """

    if channel not in CHANNELS:
        raise ValueError(f"Unsupported notification channel: {channel}")
    key = dedupe_key.strip()
    if not key:
        raise ValueError("A notification dedupe key is required.")

    values = {
        "id": uuid.uuid4(),
        "channel": channel,
        "event_type": event_type,
        "order_id": order_id,
        "destination": destination,
        "payload": payload or {},
        "dedupe_key": key,
        "status": "pending",
        "attempts": 0,
        "next_attempt_at": available_at or _utcnow(),
    }
    statement = (
        pg_insert(NotificationOutbox)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
        .returning(NotificationOutbox.id)
    )
    inserted = session.scalar(statement)
    if inserted is None:
        existing = session.scalar(
            select(NotificationOutbox).where(NotificationOutbox.dedupe_key == key)
        )
        if existing is None:  # pragma: no cover - only on an inconsistent read
            raise RuntimeError("The notification outbox row disappeared.")
        return existing
    row = session.get(NotificationOutbox, inserted)
    if row is None:  # pragma: no cover - insert just returned this id
        raise RuntimeError("The notification outbox row could not be loaded.")
    return row


# --------------------------------------------------------------------- providers
def _whatsapp_enabled() -> bool:
    from app.services.whatsapp_server_client import _enabled

    return _enabled()


def _send_whatsapp(row: NotificationOutbox) -> tuple[bool, str | None, str | None]:
    from app.services.whatsapp_server_client import enqueue_template, enqueue_text

    payload = dict(row.payload or {})
    if payload.get("template_name"):
        ok = enqueue_template(
            recipient=row.destination,
            template_name=str(payload["template_name"]),
            language=str(payload.get("language", "ar")),
            variables=dict(payload.get("variables") or {}),
            idempotency_key=row.dedupe_key,
        )
    else:
        ok = enqueue_text(
            recipient=row.destination,
            body=str(payload.get("body", "")),
            idempotency_key=row.dedupe_key,
        )
    # The WhatsApp server answers 2xx once it accepted the message; it does not
    # return a provider message id, so that column stays empty for this channel.
    return (ok, None, None if ok else "whatsapp server did not accept the message")


def _push_enabled() -> bool:
    return bool(
        os.getenv("SOFRA_PUSH_ENABLED", "false").lower() in {"1", "true", "yes"}
        and os.getenv("SOFRA_PUSH_WEBHOOK_URL", "").strip()
    )


def _send_push(row: NotificationOutbox) -> tuple[bool, str | None, str | None]:
    url = os.getenv("SOFRA_PUSH_WEBHOOK_URL", "").strip()
    token = os.getenv("SOFRA_PUSH_WEBHOOK_TOKEN", "").strip()
    body = json.dumps(
        {
            "token": row.destination,
            "data": dict(row.payload or {}),
            "idempotency_key": row.dedupe_key,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            raw = response.read(2048)
            message_id = None
            try:
                decoded = json.loads(raw) if raw else {}
                message_id = decoded.get("name") or decoded.get("message_id")
            except (ValueError, AttributeError):  # pragma: no cover - defensive
                message_id = None
            identifier = str(message_id) if message_id else None
            return (200 <= response.status < 300, identifier, None)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return (False, None, f"push provider call failed: {type(exc).__name__}")


PROVIDERS: dict[str, Provider] = {
    "whatsapp": Provider(_whatsapp_enabled, _send_whatsapp),
    "push": Provider(_push_enabled, _send_push),
}


def enabled_channels() -> list[str]:
    return [
        channel
        for channel in CHANNELS
        if channel in PROVIDERS and PROVIDERS[channel].is_enabled()
    ]


# ----------------------------------------------------------------------- worker
def claim_notifications(
    session: Session,
    *,
    worker_id: str = _WORKER_ID,
    limit: int = 20,
    channels: list[str] | None = None,
    now: datetime | None = None,
) -> list[NotificationOutbox]:
    """Claim up to ``limit`` due rows for this worker.

    ``pending`` rows are due at ``next_attempt_at``; ``processing`` rows whose
    lock is older than ``LOCK_TIMEOUT`` belong to a worker that died and are
    reclaimed. ``FOR UPDATE SKIP LOCKED`` keeps concurrent workers apart.
    """

    moment = now or _utcnow()
    selected = channels if channels is not None else enabled_channels()
    if not selected:
        return []
    stale_before = moment - LOCK_TIMEOUT
    statement = (
        select(NotificationOutbox)
        .where(
            NotificationOutbox.channel.in_(selected),
            or_(
                and_(
                    NotificationOutbox.status == "pending",
                    NotificationOutbox.next_attempt_at <= moment,
                ),
                and_(
                    NotificationOutbox.status == "processing",
                    NotificationOutbox.locked_at.is_not(None),
                    NotificationOutbox.locked_at < stale_before,
                ),
            ),
        )
        .order_by(NotificationOutbox.next_attempt_at, NotificationOutbox.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    rows = list(session.scalars(statement).all())
    for row in rows:
        row.status = "processing"
        row.locked_at = moment
        row.locked_by = worker_id
        row.attempts += 1
    if rows:
        session.flush()
    return rows


def mark_sent(
    session: Session, row: NotificationOutbox, provider_message_id: str | None
) -> None:
    row.status = "sent"
    row.sent_at = _utcnow()
    row.locked_at = None
    row.locked_by = None
    row.last_error = None
    if provider_message_id:
        row.provider_message_id = provider_message_id
    session.flush()


def mark_attempt_failed(
    session: Session, row: NotificationOutbox, error: str
) -> None:
    row.last_error = error[:500]
    row.locked_at = None
    row.locked_by = None
    if row.attempts >= MAX_ATTEMPTS:
        row.status = "failed"
    else:
        row.status = "pending"
        delay = min(
            BACKOFF_BASE_SECONDS * (2 ** (row.attempts - 1)), BACKOFF_CAP_SECONDS
        )
        row.next_attempt_at = _utcnow() + timedelta(seconds=delay)
    session.flush()


def dispatch_notification(session: Session, row: NotificationOutbox) -> str:
    provider = PROVIDERS.get(row.channel)
    if provider is None:  # pragma: no cover - claim filters channels
        row.status = "pending"
        row.locked_at = None
        row.locked_by = None
        session.flush()
        return "skipped"
    ok, message_id, error = provider.send(row)
    if ok:
        mark_sent(session, row, message_id)
        return "sent"
    mark_attempt_failed(session, row, error or "provider rejected the message")
    return "retry" if row.status == "pending" else "failed"


def process_notifications(
    session: Session,
    *,
    worker_id: str = _WORKER_ID,
    limit: int = 20,
    channels: list[str] | None = None,
) -> dict[str, int]:
    """Claim and dispatch one batch. The caller commits the result."""

    counts = {"sent": 0, "retry": 0, "failed": 0, "skipped": 0}
    for row in claim_notifications(
        session, worker_id=worker_id, limit=limit, channels=channels
    ):
        outcome = dispatch_notification(session, row)
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def _worker_loop() -> None:
    from app.db.session import get_session_factory

    while not _STOP.is_set():
        if os.getenv("SOFRA_NOTIFICATION_OUTBOX_ENABLED", "false").lower() not in {
            "1",
            "true",
            "yes",
            "on",
        }:
            time.sleep(2)
            continue
        try:
            factory = get_session_factory()
            with factory() as session:
                try:
                    process_notifications(session)
                    session.commit()
                except Exception:
                    session.rollback()
                    raise
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("notification outbox worker failed: %s", exc)
        time.sleep(2)


def start_worker() -> None:
    global _THREAD
    if _THREAD is not None and _THREAD.is_alive():
        return
    _STOP.clear()
    _THREAD = threading.Thread(target=_worker_loop, name="notify-outbox", daemon=True)
    _THREAD.start()


def stop_worker() -> None:
    _STOP.set()
    if _THREAD is not None:
        _THREAD.join(timeout=5)


__all__ = [
    "CHANNELS",
    "LOCK_TIMEOUT",
    "MAX_ATTEMPTS",
    "PROVIDERS",
    "Provider",
    "claim_notifications",
    "dispatch_notification",
    "enabled_channels",
    "enqueue_notification",
    "mark_attempt_failed",
    "mark_sent",
    "process_notifications",
    "start_worker",
    "stop_worker",
]
