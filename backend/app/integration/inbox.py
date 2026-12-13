"""Durable inbox: verify, deduplicate, order and record events.

Phase 1 handlers are observation-only. The inbox never calls a payment,
refund, discount or loyalty function itself; the caller supplies the handler.
Sequence gaps are stored durably as ``deferred`` and are drained in order once
the missing sequence arrives.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.integration.contract import (
    Compatibility,
    IntegrationEnvelope,
    check_compatibility,
    parse_envelope,
)
from app.integration.models import IntegrationInbox, IntegrationInboxCursor
from app.integration.security import Verifier

MAX_ATTEMPTS = 5
BACKOFF_BASE_SECONDS = 1
BACKOFF_CAP_SECONDS = 60
MAX_SEQUENCE_GAP = 1000
DEFER_RETRY_SECONDS = 30
DEFER_MAX_AGE_SECONDS = 3600
GAP_UNRESOLVED_PREFIX = "gap_unresolved:"
Handler = Callable[[IntegrationEnvelope], dict[str, Any]]


class InboxError(RuntimeError):
    """Base class for inbox processing failures."""


@dataclass(frozen=True)
class ReceiveResult:
    row_id: UUID
    status: str
    duplicate: bool
    reason: str | None = None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _backoff(attempts: int, moment: datetime) -> datetime:
    delay = min(
        BACKOFF_BASE_SECONDS * (2 ** max(0, attempts - 1)),
        BACKOFF_CAP_SECONDS,
    )
    return moment + timedelta(seconds=delay)


def _find_existing(
    session: Session, *, owner: str, source: str, event_id: str
) -> IntegrationInbox | None:
    return session.scalar(
        select(IntegrationInbox).where(
            IntegrationInbox.owner == owner,
            IntegrationInbox.source == source,
            IntegrationInbox.event_id == event_id,
        )
    )


def _existing_sequence(
    session: Session,
    *,
    owner: str,
    source: str,
    aggregate_id: str,
    sequence: int,
) -> IntegrationInbox | None:
    return session.scalar(
        select(IntegrationInbox)
        .where(
            IntegrationInbox.owner == owner,
            IntegrationInbox.source == source,
            IntegrationInbox.aggregate_id == aggregate_id,
            IntegrationInbox.sequence == sequence,
            IntegrationInbox.status.in_(
                [
                    "received",
                    "processing",
                    "applied",
                    "deferred",
                    "failed",
                    "dead_letter",
                ]
            ),
        )
        .order_by(IntegrationInbox.received_at, IntegrationInbox.id)
    )


def _cursor(
    session: Session, *, owner: str, source: str, aggregate_id: str
) -> IntegrationInboxCursor:
    """Lock the per-aggregate cursor; all ordering decisions happen under it."""
    statement = (
        select(IntegrationInboxCursor)
        .where(
            IntegrationInboxCursor.owner == owner,
            IntegrationInboxCursor.source == source,
            IntegrationInboxCursor.aggregate_id == aggregate_id,
        )
        .with_for_update()
    )
    cursor = session.scalar(statement)
    if cursor is not None:
        return cursor
    try:
        with session.begin_nested():
            cursor = IntegrationInboxCursor(
                owner=owner,
                source=source,
                aggregate_id=aggregate_id,
                last_sequence=0,
                highest_seen_sequence=0,
            )
            session.add(cursor)
            session.flush()
        return cursor
    except IntegrityError:
        cursor = session.scalar(statement)
        if cursor is None:
            raise InboxError("inbox cursor could not be created")
        return cursor


def _insert_row(
    session: Session,
    row: IntegrationInbox,
    *,
    owner: str,
    source: str,
    event_id: str,
) -> IntegrationInbox:
    try:
        with session.begin_nested():
            session.add(row)
            session.flush()
        return row
    except IntegrityError:
        existing = _find_existing(
            session, owner=owner, source=source, event_id=event_id
        )
        if existing is None:
            raise InboxError("inbox insert was rejected")
        return existing


def _new_row(
    *,
    owner: str,
    envelope: IntegrationEnvelope,
    raw_body: bytes,
    signature_header: str | None,
    status: str,
    moment: datetime,
    result: dict[str, Any] | None = None,
    last_error: str | None = None,
    next_attempt_at: datetime | None = None,
) -> IntegrationInbox:
    return IntegrationInbox(
        owner=owner,
        source=envelope.source,
        event_id=envelope.event_id,
        event_type=envelope.event_type,
        schema_version=envelope.schema_version,
        sequence=envelope.sequence,
        aggregate_id=envelope.aggregate_id,
        correlation_id=envelope.correlation_id,
        idempotency_key=envelope.idempotency_key,
        kid=envelope.kid,
        occurred_at=envelope.occurred_at,
        raw_body=raw_body.decode("utf-8"),
        signature_header=signature_header,
        body_sha256=hashlib.sha256(raw_body).hexdigest(),
        status=status,
        attempts=0,
        conflict_count=0,
        next_attempt_at=next_attempt_at or moment,
        last_error=last_error,
        result=result,
        processed_at=moment
        if status in ("applied", "ignored", "incompatible", "dead_letter")
        else None,
    )


def _store_invalid(
    session: Session,
    *,
    owner: str,
    raw_body: bytes,
    signature_header: str | None,
    reason: str,
    moment: datetime,
    row: IntegrationInbox | None,
) -> IntegrationInbox:
    digest = hashlib.sha256(raw_body).hexdigest()
    if row is None:
        row = IntegrationInbox(
            owner=owner,
            source="unknown",
            event_id=digest[:64],
            event_type="invalid",
            schema_version=0,
            sequence=0,
            aggregate_id=str(UUID(int=int(digest[:32], 16))),
            correlation_id="invalid",
            idempotency_key=f"invalid:{digest}",
            kid="unknown",
            occurred_at=moment.isoformat(),
            raw_body=raw_body.decode("utf-8", errors="replace"),
            signature_header=signature_header,
            body_sha256=digest,
            status="failed",
            attempts=1,
            conflict_count=0,
            next_attempt_at=_backoff(1, moment),
            last_error=reason[:500],
            result={"effect": "none", "reason": "invalid_contract"},
            processed_at=moment,
        )
        row = _insert_row(
            session, row, owner=owner, source="unknown", event_id=digest[:64]
        )
    else:
        row.status = "failed"
        row.last_error = reason[:500]
        row.processed_at = moment
    session.flush()
    return row


def _deferred_count(
    session: Session, *, owner: str, source: str, aggregate_id: str
) -> int:
    deferred = session.scalar(
        select(func.count())
        .select_from(IntegrationInbox)
        .where(
            IntegrationInbox.owner == owner,
            IntegrationInbox.source == source,
            IntegrationInbox.aggregate_id == aggregate_id,
            IntegrationInbox.status == "deferred",
        )
    )
    unresolved = session.scalar(
        select(func.count())
        .select_from(IntegrationInbox)
        .where(
            IntegrationInbox.owner == owner,
            IntegrationInbox.source == source,
            IntegrationInbox.aggregate_id == aggregate_id,
            IntegrationInbox.status == "dead_letter",
            IntegrationInbox.last_error.like(f"{GAP_UNRESOLVED_PREFIX}%"),
        )
    )
    return int(deferred or 0) + int(unresolved or 0)


def _note_gap(
    cursor: IntegrationInboxCursor, sequence: int, moment: datetime
) -> None:
    cursor.highest_seen_sequence = max(cursor.highest_seen_sequence, sequence)
    if cursor.gap_detected_at is None:
        cursor.gap_detected_at = moment
    cursor.updated_at = moment


def _close_gap_if_complete(
    cursor: IntegrationInboxCursor, moment: datetime
) -> None:
    if cursor.highest_seen_sequence <= cursor.last_sequence:
        cursor.gap_detected_at = None
    cursor.updated_at = moment


def _age_out_gap_rows(
    session: Session,
    *,
    owner: str,
    source: str,
    aggregate_id: str,
    expected: int,
    moment: datetime,
) -> None:
    cutoff = moment - timedelta(seconds=DEFER_MAX_AGE_SECONDS)
    rows = list(
        session.scalars(
            select(IntegrationInbox)
            .where(
                IntegrationInbox.owner == owner,
                IntegrationInbox.source == source,
                IntegrationInbox.aggregate_id == aggregate_id,
                IntegrationInbox.status == "deferred",
                IntegrationInbox.sequence > expected,
                IntegrationInbox.received_at <= cutoff,
            )
            .order_by(IntegrationInbox.sequence)
        )
    )
    for row in rows:
        row.status = "dead_letter"
        row.last_error = f"{GAP_UNRESOLVED_PREFIX}expected={expected}"[:500]
        row.next_attempt_at = moment + timedelta(seconds=DEFER_RETRY_SECONDS)
    if rows:
        session.flush()


def _apply_candidate(
    session: Session,
    *,
    row: IntegrationInbox,
    cursor: IntegrationInboxCursor,
    handler: Handler,
    moment: datetime,
) -> tuple[bool, str]:
    if row.status == "dead_letter":
        # Re-arm a previously unresolved gap row when the missing event arrives.
        row.status = "received"
        row.last_error = None
        row.next_attempt_at = moment
    row.attempts += 1
    if row.attempts > MAX_ATTEMPTS:
        row.status = "dead_letter"
        row.last_error = "handler_attempts_exhausted"[:500]
        session.flush()
        return False, "dead_letter"
    try:
        envelope = parse_envelope(row.raw_body.encode("utf-8"))
        result = handler(envelope)
    except Exception as exc:  # noqa: BLE001 - handler errors are recorded, not leaked
        row.status = (
            "dead_letter" if row.attempts >= MAX_ATTEMPTS else "failed"
        )
        row.last_error = str(exc)[:500] or "handler_failed"
        row.next_attempt_at = _backoff(row.attempts, moment)
        session.flush()
        return False, row.status
    row.status = "applied"
    row.result = result
    row.processed_at = moment
    row.last_error = None
    cursor.last_sequence = row.sequence
    cursor.highest_seen_sequence = max(cursor.highest_seen_sequence, row.sequence)
    cursor.updated_at = moment
    session.flush()
    return True, "applied"


def _drain_deferred(
    session: Session,
    *,
    owner: str,
    source: str,
    aggregate_id: str,
    cursor: IntegrationInboxCursor,
    handler: Handler,
    moment: datetime,
) -> list[str]:
    """Apply contiguous rows only, starting at cursor.last_sequence + 1."""
    applied: list[str] = []
    expected = cursor.last_sequence + 1
    while True:
        rows = list(
            session.scalars(
                select(IntegrationInbox)
                .where(
                    IntegrationInbox.owner == owner,
                    IntegrationInbox.source == source,
                    IntegrationInbox.aggregate_id == aggregate_id,
                    IntegrationInbox.sequence >= expected,
                    or_(
                        IntegrationInbox.status.in_(["received", "deferred"]),
                        and_(
                            IntegrationInbox.status == "dead_letter",
                            IntegrationInbox.last_error.like(
                                f"{GAP_UNRESOLVED_PREFIX}%"
                            ),
                        ),
                    ),
                )
                .order_by(IntegrationInbox.sequence, IntegrationInbox.received_at)
                .limit(MAX_SEQUENCE_GAP + 1)
            )
        )
        progressed = False
        for row in rows:
            if row.sequence < expected:
                continue
            if row.sequence > expected:
                _age_out_gap_rows(
                    session,
                    owner=owner,
                    source=source,
                    aggregate_id=aggregate_id,
                    expected=expected,
                    moment=moment,
                )
                return applied
            ok, _ = _apply_candidate(
                session,
                row=row,
                cursor=cursor,
                handler=handler,
                moment=moment,
            )
            progressed = True
            if not ok:
                return applied
            applied.append(row.event_id)
            expected = cursor.last_sequence + 1
        if not progressed:
            _close_gap_if_complete(cursor, moment)
            return applied


def receive(
    session: Session,
    *,
    owner: str,
    raw_body: bytes,
    headers: Mapping[str, str],
    verifier: Verifier,
    handler: Handler,
    now: datetime | None = None,
    _row: IntegrationInbox | None = None,
) -> ReceiveResult:
    """Verify, parse, order and record one event. The caller owns the commit."""
    moment = now or _utcnow()
    signature_header = dict(headers).get("x-sofra-signature")
    if _row is None:
        verifier.verify(raw_body, headers, now=int(moment.timestamp()))
    else:
        signature_header = _row.signature_header
        if hashlib.sha256(raw_body).hexdigest() != _row.body_sha256:
            raise InboxError("stored body digest mismatch")
        if not signature_header:
            raise InboxError("stored signature header missing")
        stored_kid = verifier.verify_stored(raw_body, signature_header)
        if _row.kid and _row.kid != stored_kid:
            raise InboxError("stored key id mismatch")

    try:
        envelope = parse_envelope(raw_body)
    except ValueError as exc:
        reason = f"invalid_contract:{exc}"[:500]
        invalid = _store_invalid(
            session,
            owner=owner,
            raw_body=raw_body,
            signature_header=signature_header,
            reason=reason,
            moment=moment,
            row=_row,
        )
        return ReceiveResult(invalid.id, "failed", False, "invalid_contract")

    compatibility: Compatibility = check_compatibility(envelope)
    if not compatibility.compatible:
        reason = compatibility.reason or "incompatible"
        if _row is None:
            existing = _find_existing(
                session,
                owner=owner,
                source=envelope.source,
                event_id=envelope.event_id,
            )
            if existing is not None:
                return ReceiveResult(
                    existing.id,
                    existing.status,
                    True,
                    existing.last_error or reason,
                )
            row = _new_row(
                owner=owner,
                envelope=envelope,
                raw_body=raw_body,
                signature_header=signature_header,
                status="incompatible",
                moment=moment,
                result={"effect": "none", "reason": reason},
                last_error=reason,
            )
            row = _insert_row(
                session,
                row,
                owner=owner,
                source=envelope.source,
                event_id=envelope.event_id,
            )
        else:
            row = _row
            row.status = "incompatible"
            row.last_error = reason
            row.result = {"effect": "none", "reason": reason}
            row.processed_at = moment
            session.flush()
        return ReceiveResult(row.id, "incompatible", False, reason)

    if _row is None:
        existing = _find_existing(
            session,
            owner=owner,
            source=envelope.source,
            event_id=envelope.event_id,
        )
        if existing is not None:
            return ReceiveResult(
                existing.id,
                existing.status,
                True,
                (existing.result or {}).get("reason") or existing.last_error,
            )
    else:
        if _row.source != envelope.source or _row.aggregate_id != envelope.aggregate_id:
            raise InboxError("stored row does not match the signed envelope")
        if _row.status in ("applied", "ignored", "incompatible", "conflict"):
            return ReceiveResult(_row.id, _row.status, True, _row.last_error)

    cursor = _cursor(
        session,
        owner=owner,
        source=envelope.source,
        aggregate_id=envelope.aggregate_id,
    )
    expected = cursor.last_sequence + 1

    if _row is None:
        # Re-check under the aggregate lock: a concurrent duplicate may have
        # committed between the first lookup and cursor acquisition.
        duplicate_after_lock = _find_existing(
            session,
            owner=owner,
            source=envelope.source,
            event_id=envelope.event_id,
        )
        if duplicate_after_lock is not None:
            return ReceiveResult(
                duplicate_after_lock.id,
                duplicate_after_lock.status,
                True,
                (duplicate_after_lock.result or {}).get("reason")
                or duplicate_after_lock.last_error,
            )

    if _row is None:
        same_sequence = _existing_sequence(
            session,
            owner=owner,
            source=envelope.source,
            aggregate_id=envelope.aggregate_id,
            sequence=envelope.sequence,
        )
        if same_sequence is not None and same_sequence.event_id != envelope.event_id:
            same_sequence.conflict_count += 1
            same_sequence.last_error = (
                f"sequence_conflict:{envelope.event_id}"[:500]
            )
            session.flush()
            return ReceiveResult(
                same_sequence.id, "conflict", False, "sequence_conflict"
            )

        if envelope.sequence <= cursor.last_sequence:
            row = _new_row(
                owner=owner,
                envelope=envelope,
                raw_body=raw_body,
                signature_header=signature_header,
                status="ignored",
                moment=moment,
                result={
                    "effect": "none",
                    "reason": "stale_sequence",
                    "last_sequence": cursor.last_sequence,
                },
            )
            row = _insert_row(
                session,
                row,
                owner=owner,
                source=envelope.source,
                event_id=envelope.event_id,
            )
            return ReceiveResult(row.id, "ignored", False, "stale_sequence")

        if envelope.sequence > expected + MAX_SEQUENCE_GAP - 1:
            row = _new_row(
                owner=owner,
                envelope=envelope,
                raw_body=raw_body,
                signature_header=signature_header,
                status="dead_letter",
                moment=moment,
                result={"effect": "none", "reason": "gap_too_large"},
                last_error=(
                    f"gap_too_large:expected={expected},received={envelope.sequence}"
                )[:500],
                next_attempt_at=moment + timedelta(seconds=DEFER_RETRY_SECONDS),
            )
            row = _insert_row(
                session,
                row,
                owner=owner,
                source=envelope.source,
                event_id=envelope.event_id,
            )
            _note_gap(cursor, envelope.sequence, moment)
            return ReceiveResult(row.id, "dead_letter", False, "gap_too_large")

        if envelope.sequence > expected:
            if _deferred_count(
                session,
                owner=owner,
                source=envelope.source,
                aggregate_id=envelope.aggregate_id,
            ) >= MAX_SEQUENCE_GAP:
                row = _new_row(
                    owner=owner,
                    envelope=envelope,
                    raw_body=raw_body,
                    signature_header=signature_header,
                    status="dead_letter",
                    moment=moment,
                    result={"effect": "none", "reason": "deferred_limit_reached"},
                    last_error="deferred_limit_reached"[:500],
                    next_attempt_at=moment
                    + timedelta(seconds=DEFER_RETRY_SECONDS),
                )
                row = _insert_row(
                    session,
                    row,
                    owner=owner,
                    source=envelope.source,
                    event_id=envelope.event_id,
                )
                _note_gap(cursor, envelope.sequence, moment)
                return ReceiveResult(
                    row.id, "dead_letter", False, "deferred_limit_reached"
                )
            row = _new_row(
                owner=owner,
                envelope=envelope,
                raw_body=raw_body,
                signature_header=signature_header,
                status="deferred",
                moment=moment,
                result={"effect": "none", "reason": "deferred"},
                last_error=f"gap_waiting:expected={expected}"[:500],
                next_attempt_at=moment + timedelta(seconds=DEFER_RETRY_SECONDS),
            )
            row = _insert_row(
                session,
                row,
                owner=owner,
                source=envelope.source,
                event_id=envelope.event_id,
            )
            _note_gap(cursor, envelope.sequence, moment)
        else:
            row = _new_row(
                owner=owner,
                envelope=envelope,
                raw_body=raw_body,
                signature_header=signature_header,
                status="received",
                moment=moment,
            )
            row = _insert_row(
                session,
                row,
                owner=owner,
                source=envelope.source,
                event_id=envelope.event_id,
            )
    else:
        row = _row
        same_sequence = _existing_sequence(
            session,
            owner=owner,
            source=envelope.source,
            aggregate_id=envelope.aggregate_id,
            sequence=envelope.sequence,
        )
        if same_sequence is not None and same_sequence.id != row.id:
            row.status = "conflict"
            row.conflict_count += 1
            row.last_error = f"sequence_conflict:{same_sequence.event_id}"[:500]
            session.flush()
            return ReceiveResult(row.id, "conflict", False, "sequence_conflict")

        if envelope.sequence <= cursor.last_sequence:
            row.status = "ignored"
            row.result = {
                "effect": "none",
                "reason": "stale_sequence",
                "last_sequence": cursor.last_sequence,
            }
            row.processed_at = moment
            session.flush()
            return ReceiveResult(row.id, "ignored", False, "stale_sequence")

        if envelope.sequence > expected + MAX_SEQUENCE_GAP - 1:
            row.status = "dead_letter"
            row.last_error = (
                f"gap_too_large:expected={expected},received={envelope.sequence}"
            )[:500]
            session.flush()
            return ReceiveResult(row.id, "dead_letter", False, "gap_too_large")

        row.status = "received" if envelope.sequence == expected else "deferred"
        row.last_error = None if envelope.sequence == expected else (
            f"gap_waiting:expected={expected}"[:500]
        )
        row.next_attempt_at = (
            moment
            if envelope.sequence == expected
            else moment + timedelta(seconds=DEFER_RETRY_SECONDS)
        )
        session.flush()

    _drain_deferred(
        session,
        owner=owner,
        source=envelope.source,
        aggregate_id=envelope.aggregate_id,
        cursor=cursor,
        handler=handler,
        moment=moment,
    )

    if row.status in ("applied", "deferred", "failed", "dead_letter", "ignored"):
        reason = row.last_error if row.status != "applied" else None
        return ReceiveResult(row.id, row.status, False, reason)
    return ReceiveResult(row.id, row.status, False, row.last_error)


def retry_failed(
    session: Session,
    *,
    owner: str,
    handler: Handler,
    verifier: Verifier,
    limit: int = 50,
    now: datetime | None = None,
) -> dict[str, int]:
    """Re-run failed rows that are due, using their stored signed bytes."""
    moment = now or _utcnow()
    rows = list(
        session.scalars(
            select(IntegrationInbox)
            .where(
                IntegrationInbox.owner == owner,
                IntegrationInbox.status == "failed",
                IntegrationInbox.next_attempt_at <= moment,
            )
            .order_by(IntegrationInbox.next_attempt_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    counts = {"retried": 0, "applied": 0, "failed": 0}
    for row in rows:
        result = receive(
            session,
            owner=owner,
            raw_body=row.raw_body.encode("utf-8"),
            headers={"x-sofra-signature": row.signature_header or ""},
            verifier=verifier,
            handler=handler,
            now=moment,
            _row=row,
        )
        counts["retried"] += 1
        if result.status == "applied":
            counts["applied"] += 1
        else:
            counts["failed"] += 1
    return counts


def retry_deferred(
    session: Session,
    *,
    owner: str,
    handler: Handler,
    verifier: Verifier,
    limit: int = 50,
    now: datetime | None = None,
) -> dict[str, int]:
    """Re-evaluate durable gaps, including rows aged out as unresolved."""
    moment = now or _utcnow()
    rows = list(
        session.scalars(
            select(IntegrationInbox)
            .where(
                IntegrationInbox.owner == owner,
                IntegrationInbox.next_attempt_at <= moment,
                or_(
                    IntegrationInbox.status == "deferred",
                    and_(
                        IntegrationInbox.status == "dead_letter",
                        IntegrationInbox.last_error.like(
                            f"{GAP_UNRESOLVED_PREFIX}%"
                        ),
                    ),
                ),
            )
            .order_by(IntegrationInbox.next_attempt_at, IntegrationInbox.sequence)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    counts = {"retried": 0, "applied": 0, "deferred": 0, "failed": 0}
    for row in rows:
        result = receive(
            session,
            owner=owner,
            raw_body=row.raw_body.encode("utf-8"),
            headers={"x-sofra-signature": row.signature_header or ""},
            verifier=verifier,
            handler=handler,
            now=moment,
            _row=row,
        )
        counts["retried"] += 1
        if result.status == "applied":
            counts["applied"] += 1
        elif result.status in ("deferred", "dead_letter"):
            counts["deferred"] += 1
        else:
            counts["failed"] += 1
    return counts


def metrics(session: Session, *, owner: str) -> dict[str, int]:
    rows = session.execute(
        text(
            "SELECT status, count(*) FROM integration.integration_inbox "
            "WHERE owner = :owner GROUP BY status"
        ),
        {"owner": owner},
    ).all()
    result = {status: int(count) for status, count in rows}
    for status in (
        "received",
        "processing",
        "applied",
        "deferred",
        "ignored",
        "conflict",
        "incompatible",
        "failed",
        "dead_letter",
    ):
        result.setdefault(status, 0)
    return result
