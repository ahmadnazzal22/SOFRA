"""Startup security enforcement (Phase 4).

The validator already reported missing keys; these tests prove the *policy*:
production fails closed, local development only warns, and no secret value ever
appears in the exception or the log.
"""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from app.core.metrics import READY_STATE
from app.core.security_settings import (
    SecurityConfigurationError,
    enforce_security_settings,
    strict_security_mode,
)
from app.main import app


def _clear_secrets(monkeypatch) -> None:
    for name in (
        "AUTH_JWT_SIGNING_SECRET",
        "AUTH_OTP_HMAC_SECRET",
        "AUTH_MFA_ENCRYPTION_KEY",
        "AUTH_MFA_ENCRYPTION_KEY_FILE",
        "DATABASE_URL",
        "TEST_DATABASE_URL",
        "PAYTABS_ENABLED",
        "AUTH_WHATSAPP_ENABLED",
        "AUTH_SMS_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)


def test_strict_policy_raises_with_names_only(monkeypatch) -> None:
    _clear_secrets(monkeypatch)
    monkeypatch.setenv("AUTH_JWT_SIGNING_SECRET", "very-secret-value-123")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pw@db/sofra")

    with pytest.raises(SecurityConfigurationError) as excinfo:
        enforce_security_settings(strict=True)

    message = str(excinfo.value)
    # The configured secret is satisfied, so it is not reported...
    assert "AUTH_JWT_SIGNING_SECRET" not in message
    # ...and no value is ever part of the failure text.
    assert "very-secret-value-123" not in message
    assert "pw@" not in message
    assert "AUTH_OTP_HMAC_SECRET" in message


def test_local_policy_warns_and_continues(monkeypatch, caplog) -> None:
    _clear_secrets(monkeypatch)
    with caplog.at_level(logging.WARNING, logger="app.core.security_settings"):
        report = enforce_security_settings(strict=False)

    assert not report.ok
    assert "AUTH_JWT_SIGNING_SECRET" in caplog.text
    assert "very-secret" not in caplog.text


def test_production_selects_strict_mode(monkeypatch) -> None:
    monkeypatch.delenv("SOFRA_SECURITY_STRICT", raising=False)
    monkeypatch.setenv("SOFRA_ENV", "production")
    assert strict_security_mode() is True

    monkeypatch.setenv("SOFRA_ENV", "development")
    assert strict_security_mode() is False

    monkeypatch.setenv("SOFRA_SECURITY_STRICT", "1")
    assert strict_security_mode() is True


def test_production_startup_fails_closed(monkeypatch) -> None:
    monkeypatch.delenv("SOFRA_TESTING", raising=False)
    monkeypatch.setenv("SOFRA_ENV", "production")
    _clear_secrets(monkeypatch)

    with pytest.raises(SecurityConfigurationError):
        enforce_security_settings()


def test_test_environment_is_never_blocked(monkeypatch) -> None:
    # The suite itself runs with SOFRA_TESTING=1; even a production-looking env
    # must not turn a unit test into a startup failure.
    monkeypatch.setenv("SOFRA_ENV", "production")
    monkeypatch.setenv("SOFRA_TESTING", "1")
    report = enforce_security_settings()
    assert isinstance(report.missing, list)


def test_readiness_updates_the_prometheus_gauge() -> None:
    with TestClient(app) as client:
        response = client.get("/ready")
    assert response.status_code == 200
    samples = READY_STATE.collect()[0].samples
    assert any(sample.value == 1 for sample in samples)
