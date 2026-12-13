"""Login brute-force protection (M2).

Policy (approved in the Phase C closure request):

* 5 failed logins per phone within 15 minutes -> the phone is blocked for 15
  minutes (measured from the last counted failure).
* 30 failed logins per client IP within 1 hour -> the IP is blocked for 1 hour.

Design constraints honoured here:

* **No new dependency, no schema change.** The counters are derived from the
  existing ``auth_audit_logs`` table (``event_type`` + ``created_at`` are
  indexed; the phone/IP keys live in the JSONB ``details`` column).
* **Race-free.** Every attempt for the same phone/IP takes a PostgreSQL
  transaction-scoped advisory lock *before* counting, so two simultaneous
  attempts cannot both observe "under the limit". The failure audit row is
  committed by the caller (``login``) before the next request can count it.
* **No account enumeration.** The limit is keyed on the submitted phone number,
  whether or not an account exists, and the returned error is identical in
  both cases.
* **IP rotation does not bypass the phone limit** (the phone limit is
  independent of the IP), and a spoofed ``X-Forwarded-For`` is ignored unless
  the socket peer is a configured trusted proxy (see ``core.client_ip``).

Known limitation (documented, needs a migration to improve): counting filters
on the JSONB key without a dedicated index, so the count scans the
``auth.login.failed`` rows of the time window. A dedicated ``login_attempts``
table with a composite index would be cheaper at scale.
"""

from __future__ import annotations

import hashlib
import hmac
import math
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import AuthAuditLog
from app.services.throttling import acquire_transaction_locks, database_now

LOGIN_FAILED_EVENT = "auth.login.failed"
LOGIN_SUCCEEDED_EVENT = "auth.login.succeeded"

PHONE_MAX_FAILURES = 5
PHONE_WINDOW = timedelta(minutes=15)
PHONE_BLOCK = timedelta(minutes=15)

IP_MAX_FAILURES = 30
IP_WINDOW = timedelta(hours=1)
IP_BLOCK = timedelta(hours=1)

MAX_USER_AGENT_LENGTH = 255

PHONE_KEY_FIELD = "phone_key"
CLIENT_IP_FIELD = "client_ip"

GENERIC_RATE_LIMIT_MESSAGE = "Too many attempts. Please try again later."


class LoginRateLimited(RuntimeError):
    """Raised before any credential check when the caller is throttled."""

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__(GENERIC_RATE_LIMIT_MESSAGE)
        self.retry_after_seconds = max(0, int(retry_after_seconds))


def phone_audit_key(phone_e164: str, settings: AuthSettings) -> str:
    """Keyed (non-reversible) key used to count failures for one phone number.

    Domain-separated from OTP HMACs by the ``login-throttle:phone:`` prefix.
    """
    return hmac.new(
        settings.otp_hmac_secret,
        f"login-throttle:phone:{phone_e164}".encode(),
        hashlib.sha256,
    ).hexdigest()


def login_audit_details(
    phone_e164: str,
    settings: AuthSettings,
    *,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> dict[str, str]:
    """Non-secret audit context shared by login success and failure events."""
    details = {PHONE_KEY_FIELD: phone_audit_key(phone_e164, settings)}
    if client_ip:
        details[CLIENT_IP_FIELD] = client_ip
    if user_agent:
        details["user_agent"] = user_agent[:MAX_USER_AGENT_LENGTH]
    return details


def _acquire_attempt_locks(session: Session, lock_keys: list[str]) -> None:
    """Serialise attempts per phone/IP inside the current transaction."""
    acquire_transaction_locks(session, lock_keys)


def _stats(
    session: Session,
    *,
    field: str,
    value: str,
    event_type: str,
    since: datetime,
    now: datetime,
) -> tuple[int, datetime | None]:
    count, last = session.execute(
        select(func.count(), func.max(AuthAuditLog.created_at)).where(
            AuthAuditLog.event_type == event_type,
            AuthAuditLog.created_at >= since,
            AuthAuditLog.created_at <= now,
            AuthAuditLog.details.op("->>")(field) == value,
        )
    ).one()
    return int(count or 0), last


def _last_success(
    session: Session, *, phone_key: str, now: datetime
) -> datetime | None:
    return session.scalar(
        select(func.max(AuthAuditLog.created_at)).where(
            AuthAuditLog.event_type == LOGIN_SUCCEEDED_EVENT,
            AuthAuditLog.created_at <= now,
            AuthAuditLog.details.op("->>")(PHONE_KEY_FIELD) == phone_key,
        )
    )


def enforce_login_rate_limit(
    session: Session,
    *,
    phone_e164: str,
    settings: AuthSettings,
    client_ip: str | None = None,
    now: datetime | None = None,
) -> None:
    """Raise :class:`LoginRateLimited` when the phone or IP is throttled.

    ``AuthAuditLog.created_at`` and the comparison instant both use the
    database statement clock unless an explicit ``now`` is supplied (tests).
    Read that clock only after acquiring the advisory locks: a request may
    wait long enough for an earlier window boundary to pass.
    """
    phone_key = phone_audit_key(phone_e164, settings)

    lock_keys = [f"login:phone:{phone_key}"]
    if client_ip:
        lock_keys.append(f"login:ip:{client_ip}")
    _acquire_attempt_locks(session, lock_keys)
    instant = now if now is not None else database_now(session)

    # A successful login resets the phone counter, so only failures after the
    # most recent success inside the window are counted.
    phone_since = instant - PHONE_WINDOW
    last_success = _last_success(session, phone_key=phone_key, now=instant)
    if last_success is not None and last_success > phone_since:
        phone_since = last_success
    phone_failures, phone_last = _stats(
        session,
        field=PHONE_KEY_FIELD,
        value=phone_key,
        event_type=LOGIN_FAILED_EVENT,
        since=phone_since,
        now=instant,
    )
    if phone_failures >= PHONE_MAX_FAILURES and phone_last is not None:
        blocked_until = phone_last + PHONE_BLOCK
        if instant < blocked_until:
            raise LoginRateLimited((blocked_until - instant).total_seconds())

    if client_ip:
        ip_failures, ip_last = _stats(
            session,
            field=CLIENT_IP_FIELD,
            value=client_ip,
            event_type=LOGIN_FAILED_EVENT,
            since=instant - IP_WINDOW,
            now=instant,
        )
        if ip_failures >= IP_MAX_FAILURES and ip_last is not None:
            blocked_until = ip_last + IP_BLOCK
            if instant < blocked_until:
                raise LoginRateLimited(
                    math.ceil((blocked_until - instant).total_seconds())
                )
