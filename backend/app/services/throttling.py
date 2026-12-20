"""Shared primitives for audit-backed throttling (login and refresh).

Both limiters count rows in ``auth_audit_logs`` and must serialise concurrent
attempts. Keeping the lock and clock helpers in one place guarantees the same
ordering (no deadlocks) and the same time semantics (statement time, not
transaction start time).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session


def acquire_transaction_locks(session: Session, lock_keys: list[str]) -> None:
    """Take transaction-scoped advisory locks in a deterministic order.

    Sorted acquisition means two requests that share locks (e.g. the same IP
    and the same session) always ask for them in the same order.
    """
    for lock_key in sorted(set(lock_keys)):
        session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": lock_key},
        )


def database_now(session: Session) -> datetime:
    """Database statement time.

    ``clock_timestamp()`` rather than ``now()``: a request that waited on an
    advisory lock started its transaction *before* the previous request
    committed, and ``now()`` would hide that row from the counter.
    """
    value = session.scalar(select(func.clock_timestamp()))
    if value is None:  # pragma: no cover - defensive
        raise RuntimeError("Database clock is unavailable.")
    return value
