from __future__ import annotations

from app.core.security_settings import validate_security_settings


def test_security_settings_reports_missing(monkeypatch) -> None:
    for name in (
        "AUTH_JWT_SIGNING_SECRET",
        "AUTH_OTP_HMAC_SECRET",
        "DATABASE_URL",
        "TEST_DATABASE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    report = validate_security_settings()
    assert not report.ok
    assert "AUTH_JWT_SIGNING_SECRET" in report.missing


def test_security_settings_ok_with_minimum(monkeypatch) -> None:
    monkeypatch.setenv("AUTH_JWT_SIGNING_SECRET", "x" * 32)
    monkeypatch.setenv("AUTH_OTP_HMAC_SECRET", "y" * 32)
    monkeypatch.setenv("AUTH_MFA_ENCRYPTION_KEY", "z" * 32)
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    monkeypatch.setenv("TEST_DATABASE_URL", "postgresql://u:p@h/test")
    report = validate_security_settings()
    assert report.ok, report.missing