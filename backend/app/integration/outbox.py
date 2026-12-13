"""Durable transactional outbox for Phase 1 messages.

The row is inserted with ``ON CONFLICT DO NOTHING`` inside the caller's
transaction. Dispatch is a separate, explicitly called step; this package is
never wired into the application lifespan in Phase 1.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.integration.contract import IntegrationEnvelope
from app.integration.models import IntegrationOutbox

MAX_ATTEMPTS = 5
BACKOFF_BASE_SECONDS = 1
BACKOFF_CAP_SECONDS = 60
LOCK_TIMEOUT = timedelta(minutes=5)


class OutboxError(RuntimeError):
    """Base class for outbox failures."""


class IdempotencyConflict(OutboxError):
    """The same idempotency key was used with a different message."""


@dataclass(frozen=True)
class DeliveryResult:
    ok: bool
    error: str | None = None
    retryable: bool = True
    detail: str | None = None


class Transport(Protocol):
    def send(
        self,
        *,
        target: str,
        event_id: str,
        body: str,
        headers: Mapping[str, str],
    ) -> DeliveryResult: ...


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def signature_values(row: IntegrationOutbox) -> dict[str, str]:
    """Rebuild the exact headers that were signed at enqueue time."""
    return {
        "x-sofra-signature": (
            f"t={row.timestamp},kid={row.kid},v1={row.signature}"
        ),
        "x-sofra-timestamp": str(row.timestamp),
        "x-sofra-event-id": row.event_id,
    }


def enqueue(
    session: Session,
    *,
    owner: str,
    envelope: IntegrationEnvelope,
    body: bytes,
    timestamp: int,
    signature: str,
) -> IntegrationOutbox:
    """Insert once in the current transaction; no commit happens here."""
    digest = hashlib.sha256(body).hexdigest()
    values = dict(
        owner=owner,
        source=envelope.source,
        target=envelope.target,
        event_id=envelope.event_id,
        event_type=envelope.event_type,
        schema_version=envelope.schema_version,
        aggregate_id=envelope.aggregate_id,
        correlation_id=envelope.correlation_id,
        idempotency_key=envelope.idempotency_key,
        kid=envelope.kid,
        timestamp=timestamp,
        body=body.decode("utf-8"),
        signature=signature,
        body_sha256=digest,
        status="pending",
        attempts=0,
    )
    by_key = session.scalar(
        select(IntegrationOutbox).where(
            IntegrationOutbox.owner == owner,
            IntegrationOutbox.idempotency_key == envelope.idempotency_key,
        )
    )
    if by_key is not None and (
        by_key.event_id != envelope.event_id or by_key.body_sha256 != digest
    ):
        raise IdempotencyConflict("idempotency key reused for a different message")

    statement = (
        pg_insert(IntegrationOutbox)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["event_id"])
        .returning(IntegrationOutbox.id)
    )
    try:
        with session.begin_nested():
            row_id: UUID | None = session.scalar(statement)
    except IntegrityError:
        row_id = None
    if row_id is not None:
        row = session.get(IntegrationOutbox, row_id)
        assert row is not None
        return row

    by_event = session.scalar(
        select(IntegrationOutbox).where(
            IntegrationOutbox.owner == owner,
            IntegrationOutbox.event_id == envelope.event_id,
        )
    )
    if by_event is not None:
        return by_event
    by_key = session.scalar(
        select(IntegrationOutbox).where(
            IntegrationOutbox.owner == owner,
            IntegrationOutbox.idempotency_key == envelope.idempotency_key,
        )
    )
    if by_key is None:
        raise OutboxError("outbox insert was rejected")
    if by_key.event_id != envelope.event_id or by_key.body_sha256 != digest:
        raise IdempotencyConflict("idempotency key reused for a different message")
    return by_key


def claim_batch(
    session: Session,
    *,
    owner: str,
    worker_id: str,
    limit: int = 50,
    now: datetime | None = None,
) -> list[IntegrationOutbox]:
    """Claim due rows with SKIP LOCKED and reclaim stale processing locks."""
    if limit < 1:
        raise ValueError("limit must be positive")
    moment = now or _utcnow()
    stale_before = moment - LOCK_TIMEOUT
    statement = (
        select(IntegrationOutbox)
        .where(
            IntegrationOutbox.owner == owner,
            IntegrationOutbox.status.in_(["pending", "processing"]),
        )
        .where(
            text(
                "(status = 'pending' AND next_attempt_at <= :moment) OR "
                "(status = 'processing' AND locked_at IS NOT NULL "
                "AND locked_at < :stale)"
            )
        )
        .params(moment=moment, stale=stale_before)
        .order_by(IntegrationOutbox.next_attempt_at, IntegrationOutbox.created_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    rows = list(session.scalars(statement))
    for row in rows:
        row.status = "processing"
        row.locked_at = moment
        row.locked_by = worker_id
        row.attempts += 1
    if rows:
        session.flush()
    return rows


def mark_sent(
    session: Session, row: IntegrationOutbox, *, detail: str | None = None
) -> None:
    row.status = "sent"
    row.sent_at = _utcnow()
    row.locked_at = None
    row.locked_by = None
    row.last_error = None
    row.last_result = "ok"
    if detail is not None:
        row.last_result = detail[:32]
    session.flush()


def mark_attempt_failed(
    session: Session,
    row: IntegrationOutbox,
    *,
    error: str,
    retryable: bool = True,
    now: datetime | None = None,
) -> str:
    """Return the new status: ``pending`` or ``dead_letter``."""
    moment = now or _utcnow()
    row.locked_at = None
    row.locked_by = None
    row.last_error = error[:500]
    if not retryable or row.attempts >= MAX_ATTEMPTS:
        row.status = "dead_letter"
    elif retryable:
        row.status = "pending"
        delay = min(
            BACKOFF_BASE_SECONDS * (2 ** max(0, row.attempts - 1)),
            BACKOFF_CAP_SECONDS,
        )
        row.next_attempt_at = moment + timedelta(seconds=delay)
    session.flush()
    return row.status


def dispatch_batch(
    session: Session,
    *,
    transport: Transport,
    owner: str,
    worker_id: str,
    limit: int = 50,
    now: datetime | None = None,
) -> dict[str, int]:
    """Dispatch a claimed batch. The caller owns the commit."""
    counts = {"delivered": 0, "retry": 0, "dead_letter": 0, "claimed": 0}
    rows = claim_batch(
        session, owner=owner, worker_id=worker_id, limit=limit, now=now
    )
    counts["claimed"] = len(rows)
    for row in rows:
        result = transport.send(
            target=row.target,
            event_id=row.event_id,
            body=row.body,
            headers=signature_values(row),
        )
        if result.ok:
            mark_sent(session, row, detail=result.detail)
            counts["delivered"] += 1
            continue
        status = mark_attempt_failed(
            session,
            row,
            error=result.error or "transport failed",
            retryable=result.retryable,
        )
        if status == "dead_letter":
            counts["dead_letter"] += 1
        else:
            counts["retry"] += 1
    return counts


def metrics(session: Session, *, owner: str) -> dict[str, int]:
    """Counts by status for the monitoring surface (no secrets included)."""
    rows = session.execute(
        text(
            "SELECT status, count(*) FROM integration.integration_outbox "
            "WHERE owner = :owner GROUP BY status"
        ),
        {"owner": owner},
    ).all()
    result = {status: int(count) for status, count in rows}
    for status in ("pending", "processing", "sent", "dead_letter"):
        result.setdefault(status, 0)
    return result
