"""M-03: phone protection is bounded and the hard block is source-scoped.

Pure policy tests: no database and no clock. PostgreSQL concurrency
behaviour is covered by the throttle suite and is NOT claimed here.
"""

from __future__ import annotations

from app.core.auth_settings import AuthSettings
from app.services.login_rate_limit import (
    PHONE_GLOBAL_MAX_DELAY_SECONDS,
    PHONE_MAX_FAILURES,
    phone_audit_key,
    phone_ip_audit_key,
    phone_progressive_delay,
)

PHONE = "+962790000001"


def _settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"o" * 32,
    )


def test_no_delay_below_the_failure_threshold() -> None:
    assert phone_progressive_delay(PHONE_MAX_FAILURES - 1) == 0


def test_delay_grows_then_is_capped() -> None:
    assert phone_progressive_delay(PHONE_MAX_FAILURES) == 1
    assert phone_progressive_delay(PHONE_MAX_FAILURES + 1) == 2
    assert phone_progressive_delay(PHONE_MAX_FAILURES + 2) == 4
    assert phone_progressive_delay(200) == PHONE_GLOBAL_MAX_DELAY_SECONDS


def test_phone_delay_can_never_become_a_long_lockout() -> None:
    assert PHONE_GLOBAL_MAX_DELAY_SECONDS <= 60


def test_hard_block_key_is_source_scoped() -> None:
    settings = _settings()
    assert phone_ip_audit_key(PHONE, "203.0.113.1", settings) != phone_ip_audit_key(
        PHONE, "203.0.113.2", settings
    )
    # The same source always maps to the same bucket.
    assert phone_ip_audit_key(PHONE, "203.0.113.1", settings) == phone_ip_audit_key(
        PHONE, "203.0.113.1", settings
    )


def test_phone_wide_key_is_stable_across_sources() -> None:
    settings = _settings()
    assert phone_audit_key(PHONE, settings) == phone_audit_key(PHONE, settings)
    assert phone_audit_key(PHONE, settings) != phone_audit_key(
        "+962790000002", settings
    )
