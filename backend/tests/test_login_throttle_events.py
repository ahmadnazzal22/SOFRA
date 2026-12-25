"""M-01: every credential failure feeds the shared login counters.

Pure configuration check: the exhaustive SQL behaviour is covered by the
PostgreSQL-backed ``test_login_rate_limit.py`` suite, which cannot run here.
"""

from __future__ import annotations

from app.services.login_rate_limit import (
    LOGIN_FAILED_EVENTS,
    LOGIN_SUCCEEDED_EVENTS,
    admin_username_throttle_key,
)


def test_all_login_surfaces_share_the_failure_counter() -> None:
    assert {
        "auth.login.failed",
        "auth.courier_login.failed",
        "auth.admin_username_login.failed",
    } <= set(LOGIN_FAILED_EVENTS)


def test_courier_success_resets_the_phone_counter() -> None:
    assert "auth.courier_login.succeeded" in LOGIN_SUCCEEDED_EVENTS


def test_admin_mfa_success_resets_the_admin_counter() -> None:
    assert "auth.admin_username_login.succeeded" in LOGIN_SUCCEEDED_EVENTS


def test_admin_throttle_key_is_canonical_for_both_paths() -> None:
    assert admin_username_throttle_key("  Admin ") == admin_username_throttle_key(
        "admin"
    )
    assert admin_username_throttle_key("admin") != admin_username_throttle_key(
        "other-admin"
    )
    # Separate namespaces: an admin success cannot reset a phone or courier key.
    assert not admin_username_throttle_key("admin").startswith(("+", "username:"))
