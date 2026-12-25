"""Refresh-session lifetime policy (H-01).

A refresh session carries two server-enforced limits:

* an **absolute** expiry (default 30 days after creation), and
* an **idle** expiry (default 7 days after the last successful rotation).

Both are evaluated against timezone-aware UTC datetimes and are enforced while
the refresh-session row is locked, before a replacement token is issued. The
values are environment-configurable but bounded; an invalid value is a
configuration error, never a silently accepted default.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

ABSOLUTE_TTL_ENV = "AUTH_REFRESH_ABSOLUTE_TTL_SECONDS"
IDLE_TTL_ENV = "AUTH_REFRESH_IDLE_TTL_SECONDS"
ABSOLUTE_TTL_DEFAULT_SECONDS = 30 * 24 * 60 * 60
IDLE_TTL_DEFAULT_SECONDS = 7 * 24 * 60 * 60
MIN_TTL_SECONDS = 60
MAX_TTL_SECONDS = 365 * 24 * 60 * 60

ABSOLUTE_EXPIRY_REASON = "absolute_expiry"
IDLE_EXPIRY_REASON = "idle_expiry"


def _ttl(name: str, default: int) -> timedelta:
    raw = os.getenv(name)
    try:
        value = default if raw is None else int(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be an integer number of seconds.") from None
    if value < MIN_TTL_SECONDS or value > MAX_TTL_SECONDS:
        raise RuntimeError(f"{name} is outside the supported range.")
    return timedelta(seconds=value)


def absolute_ttl() -> timedelta:
    """Maximum lifetime of a refresh session, measured from creation."""
    return _ttl(ABSOLUTE_TTL_ENV, ABSOLUTE_TTL_DEFAULT_SECONDS)


def idle_ttl() -> timedelta:
    """Maximum time since the last successful rotation."""
    return _ttl(IDLE_TTL_ENV, IDLE_TTL_DEFAULT_SECONDS)


def as_utc(value: datetime | None) -> datetime | None:
    """Normalize a stored timestamp to aware UTC (naive values are taken as UTC)."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def evaluate_session_expiry(
    *,
    expires_at: datetime | None,
    last_used_at: datetime | None,
    now: datetime,
    idle: timedelta,
) -> str | None:
    """Return the revoke reason when a session is expired, else ``None``.

    The boundary instant itself is expired (``now >= expires_at``), so an
    exactly-expired session can never be rotated.
    """
    moment = as_utc(now)
    if moment is None:  # pragma: no cover - ``now`` is required
        raise ValueError("now is required")
    absolute = as_utc(expires_at)
    if absolute is not None and moment >= absolute:
        return ABSOLUTE_EXPIRY_REASON
    touched = as_utc(last_used_at)
    if touched is not None and moment >= touched + idle:
        return IDLE_EXPIRY_REASON
    return None
