"""Refresh-endpoint abuse protection (Phase C, M4 of the closure request).

Approved policy:

* **30 invalid refresh attempts per IP within 10 minutes** → the IP is blocked
  for **15 minutes**.
* **10 rotations per session within 5 minutes** → further rotations get `429`
  with `Retry-After`.

Design rules honoured here:

* No new dependency (no Redis) and no schema change: counters are derived from
  the existing ``auth_audit_logs`` rows, serialised with PostgreSQL
  transaction-scoped advisory locks.
* **The session is never revoked because of rate limiting.** Revocation stays
  exclusively tied to refresh-token reuse detection.
* The raw refresh token is never stored: rejections are recorded per client IP
  only, rotations by session id (already the case).
* Growth is bounded: invalid attempts are capped per IP/window, and one
  append-only lockout marker preserves the 15-minute block after those
  attempts leave the counting window.
* Windows are evaluated against the database clock (``clock_timestamp()``),
  matching ``AuthAuditLog.created_at``.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.authentication import AuthAuditLog
from app.services.throttling import acquire_transaction_locks, database_now

REFRESH_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{64}$")

REJECTED_EVENT = "auth.refresh.rejected"
ROTATED_EVENT = "auth.refresh.rotated"
IP_BLOCKED_EVENT = "auth.refresh.ip_blocked"

INVALID_IP_LIMIT = 30
INVALID_IP_WINDOW = timedelta(minutes=10)
INVALID_IP_BLOCK = timedelta(minutes=15)

SESSION_ROTATION_LIMIT = 10
SESSION_ROTATION_WINDOW = timedelta(minutes=5)

MAX_REJECTION_ROWS_PER_WINDOW = 60

GENERIC_REFRESH_RATE_LIMIT_MESSAGE = "Too many attempts. Please try again later."


class RefreshRateLimited(RuntimeError):
    """Raised when the caller must back off; never revokes the session."""

    def __init__(self, retry_after_seconds: float) -> None:
        super().__init__(GENERIC_REFRESH_RATE_LIMIT_MESSAGE)
        self.retry_after_seconds = max(0, int(math.ceil(retry_after_seconds)))


def is_well_formed_token(raw_token: str) -> bool:
    """Check the opaque refresh-token shape (tokens are 48 random bytes)."""
    return bool(REFRESH_TOKEN_PATTERN.fullmatch(raw_token))


def _count_rejections(
    session: Session, *, client_ip: str, since: datetime, now: datetime
) -> tuple[int, datetime | None]:
    count, last = session.execute(
        select(func.count(), func.max(AuthAuditLog.created_at)).where(
            AuthAuditLog.event_type == REJECTED_EVENT,
            AuthAuditLog.created_at >= since,
            AuthAuditLog.created_at <= now,
            AuthAuditLog.details.op("->>")("client_ip") == client_ip,
        )
    ).one()
    return int(count or 0), last


def enforce_invalid_attempt_ip_limit(
    session: Session,
    *,
    client_ip: str | None,
    now: datetime | None = None,
) -> None:
    """Block an IP that produced too many invalid refresh attempts."""
    if not client_ip:
        return
    acquire_transaction_locks(session, [f"refresh:ip:{client_ip}"])
    instant = now if now is not None else database_now(session)
    blocked_at = session.scalar(
        select(func.max(AuthAuditLog.created_at)).where(
            AuthAuditLog.event_type == IP_BLOCKED_EVENT,
            AuthAuditLog.details.op("->>")("client_ip") == client_ip,
        )
    )
    if blocked_at is not None:
        blocked_until = blocked_at + INVALID_IP_BLOCK
        if instant < blocked_until:
            raise RefreshRateLimited((blocked_until - instant).total_seconds())

    failures, last = _count_rejections(
        session, client_ip=client_ip, since=instant - INVALID_IP_WINDOW, now=instant
    )
    if failures >= INVALID_IP_LIMIT and last is not None:
        blocked_until = instant + INVALID_IP_BLOCK
        session.add(
            AuthAuditLog(
                event_type=IP_BLOCKED_EVENT,
                created_at=func.clock_timestamp(),
                details={"reason": "rate_limited", "client_ip": client_ip},
            )
        )
        # The route raises 429 immediately after this check. Persist the
        # lockout marker so it survives that request's rollback.
        session.commit()
        raise RefreshRateLimited((blocked_until - instant).total_seconds())


def enforce_session_rotation_budget(
    session: Session,
    session_id,
    *,
    now: datetime | None = None,
) -> None:
    """Bound how often one session may rotate (protects DB locks/audit volume)."""
    acquire_transaction_locks(session, [f"refresh:session:{session_id}"])
    instant = now if now is not None else database_now(session)
    rotations = session.scalar(
        select(func.count())
        .select_from(AuthAuditLog)
        .where(
            AuthAuditLog.event_type == ROTATED_EVENT,
            AuthAuditLog.created_at >= instant - SESSION_ROTATION_WINDOW,
            AuthAuditLog.created_at <= instant,
            AuthAuditLog.details.op("->>")("session_id") == str(session_id),
        )
    )
    if int(rotations or 0) >= SESSION_ROTATION_LIMIT:
        raise RefreshRateLimited(SESSION_ROTATION_WINDOW.total_seconds())


def record_invalid_attempt(
    session: Session,
    *,
    client_ip: str | None,
    now: datetime | None = None,
) -> None:
    """Persist one rejected attempt (bounded), so it survives the 401 rollback.

    The write is deliberately committed: the route raises HTTPException right
    after, which would otherwise roll the audit row back and make the counter
    useless. Nothing else is pending on this path (the token was rejected
    before any mutation).
    """
    if not client_ip:
        return
    acquire_transaction_locks(session, [f"refresh:ip:{client_ip}"])
    instant = now if now is not None else database_now(session)
    failures, _ = _count_rejections(
        session, client_ip=client_ip, since=instant - INVALID_IP_WINDOW, now=instant
    )
    if failures >= MAX_REJECTION_ROWS_PER_WINDOW:
        return
    session.add(
        AuthAuditLog(
            event_type=REJECTED_EVENT,
            created_at=func.clock_timestamp(),
            details={"reason": "invalid_refresh_token", "client_ip": client_ip},
        )
    )
    session.commit()
