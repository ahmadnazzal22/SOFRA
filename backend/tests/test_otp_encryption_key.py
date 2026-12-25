"""M-08: OTP encryption key resolution.

Pure configuration tests: no database, no provider and no environment file.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import InvalidToken

from app.core.auth_settings import AuthSettings
from app.services.otp import (
    TestOtpProvider,
    _decode_stored_code,
    _decrypt_code,
    _encrypt_code,
)

JWT_SECRET = "j" * 32
OTP_SECRET = "o" * 32
MFA_KEY = base64.urlsafe_b64encode(b"m" * 32).decode().rstrip("=")
DEDICATED_OTP_KEY = base64.urlsafe_b64encode(b"d" * 32).decode().rstrip("=")


@pytest.fixture
def base_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTH_JWT_SIGNING_SECRET", JWT_SECRET)
    monkeypatch.setenv("AUTH_OTP_HMAC_SECRET", OTP_SECRET)
    monkeypatch.setenv("AUTH_MFA_ENCRYPTION_KEY", MFA_KEY)
    monkeypatch.delenv("AUTH_OTP_ENCRYPTION_KEY", raising=False)


def test_key_is_derived_when_not_configured(base_environment: None) -> None:
    settings = AuthSettings.from_environment()
    assert settings.otp_encryption_key is not None
    assert len(settings.otp_encryption_key) == 32
    # Deterministic across loads, and independent of the HMAC secret itself.
    assert settings.otp_encryption_key == AuthSettings.from_environment().otp_encryption_key
    assert settings.otp_encryption_key != settings.otp_hmac_secret


def test_dedicated_key_wins(
    base_environment: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AUTH_OTP_ENCRYPTION_KEY", DEDICATED_OTP_KEY)
    settings = AuthSettings.from_environment()
    assert settings.otp_encryption_key == b"d" * 32


def test_ciphertext_roundtrip_and_tamper_fail_closed() -> None:
    key = b"k" * 32
    ciphertext = _encrypt_code("123456", key)
    assert _decode_stored_code(ciphertext, key) == "123456"
    # Wrong key / tampered ciphertext: no code, no exception.
    assert _decode_stored_code(ciphertext, b"z" * 32) is None
    assert _decode_stored_code("not-a-fernet-token", key) is None
    with pytest.raises(InvalidToken):
        _decrypt_code("not-a-fernet-token", key)


class _RecordingSession:
    """Minimal Session double: records writes, never touches a database."""

    def __init__(self) -> None:
        self.executed: list[object] = []
        self.added: list[object] = []

    def execute(self, statement: object) -> None:
        self.executed.append(statement)

    def add(self, row: object) -> None:
        self.added.append(row)

    def flush(self) -> None:
        pass


def _expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=2)


def test_store_otp_rejects_a_missing_key_without_writing() -> None:
    session = _RecordingSession()
    with pytest.raises(ValueError):
        TestOtpProvider.store_otp(
            session,
            "+962790000001",
            "registration",
            "123456",
            _expires_at(),
            encryption_key=None,  # type: ignore[arg-type]
        )
    assert session.executed == []
    assert session.added == []


def test_store_otp_rejects_a_short_key_without_writing() -> None:
    session = _RecordingSession()
    with pytest.raises(ValueError):
        TestOtpProvider.store_otp(
            session,
            "+962790000001",
            "registration",
            "123456",
            _expires_at(),
            encryption_key=b"short",
        )
    assert session.executed == []
    assert session.added == []


def test_store_otp_persists_only_ciphertext() -> None:
    session = _RecordingSession()
    key = b"k" * 32
    TestOtpProvider.store_otp(
        session,
        "+962790000001",
        "registration",
        "123456",
        _expires_at(),
        encryption_key=key,
    )
    assert len(session.added) == 1
    stored = session.added[0].code  # type: ignore[attr-defined]
    assert stored != "123456"
    assert "123456" not in stored
    assert _decode_stored_code(stored, key) == "123456"
