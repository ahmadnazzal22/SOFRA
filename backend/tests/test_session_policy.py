"""Unit tests for the refresh-session lifetime policy (H-01).

Pure: no database, no wall clock and no environment leakage (monkeypatch only).
The integration side (rotation rejecting an expired row, revocation reasons)
lives in ``test_jwt_security.py``.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services import session_policy

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
IDLE = timedelta(days=7)


def _evaluate(
    *,
    expires_at: datetime | None,
    last_used_at: datetime | None,
    now: datetime = NOW,
) -> str | None:
    return session_policy.evaluate_session_expiry(
        expires_at=expires_at,
        last_used_at=last_used_at,
        now=now,
        idle=IDLE,
    )


def test_active_session_is_not_expired() -> None:
    assert (
        _evaluate(
            expires_at=NOW + timedelta(days=30),
            last_used_at=NOW - timedelta(hours=1),
        )
        is None
    )


def test_absolute_expiry_boundary_instant_is_expired() -> None:
    assert (
        _evaluate(expires_at=NOW, last_used_at=NOW)
        == session_policy.ABSOLUTE_EXPIRY_REASON
    )


def test_one_microsecond_before_absolute_expiry_is_valid() -> None:
    assert (
        _evaluate(
            expires_at=NOW + timedelta(microseconds=1),
            last_used_at=NOW,
        )
        is None
    )


def test_idle_expiry_boundary_instant_is_expired() -> None:
    assert (
        _evaluate(
            expires_at=NOW + timedelta(days=30),
            last_used_at=NOW - IDLE,
        )
        == session_policy.IDLE_EXPIRY_REASON
    )


def test_one_second_before_idle_expiry_is_valid() -> None:
    assert (
        _evaluate(
            expires_at=NOW + timedelta(days=30),
            last_used_at=NOW - IDLE + timedelta(seconds=1),
        )
        is None
    )


def test_absolute_expiry_takes_precedence_when_both_are_expired() -> None:
    assert (
        _evaluate(expires_at=NOW - timedelta(days=1), last_used_at=NOW - IDLE)
        == session_policy.ABSOLUTE_EXPIRY_REASON
    )


def test_naive_timestamps_are_treated_as_utc() -> None:
    naive_now = NOW.replace(tzinfo=None)
    assert (
        _evaluate(
            expires_at=naive_now,
            last_used_at=naive_now,
            now=NOW,
        )
        == session_policy.ABSOLUTE_EXPIRY_REASON
    )


def test_missing_timestamps_do_not_expire() -> None:
    assert _evaluate(expires_at=None, last_used_at=None) is None


def test_defaults_are_bounded_and_configurable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(session_policy.ABSOLUTE_TTL_ENV, raising=False)
    monkeypatch.delenv(session_policy.IDLE_TTL_ENV, raising=False)
    assert session_policy.absolute_ttl() == timedelta(
        seconds=session_policy.ABSOLUTE_TTL_DEFAULT_SECONDS
    )
    assert session_policy.idle_ttl() == timedelta(
        seconds=session_policy.IDLE_TTL_DEFAULT_SECONDS
    )

    monkeypatch.setenv(session_policy.ABSOLUTE_TTL_ENV, "86400")
    monkeypatch.setenv(session_policy.IDLE_TTL_ENV, "3600")
    assert session_policy.absolute_ttl() == timedelta(days=1)
    assert session_policy.idle_ttl() == timedelta(hours=1)


@pytest.mark.parametrize("value", ["0", "59", "999999999", "not-a-number"])
def test_invalid_ttl_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(session_policy.ABSOLUTE_TTL_ENV, value)
    with pytest.raises(RuntimeError):
        session_policy.absolute_ttl()
