"""M9 — token lifetime, refresh rotation and password policy regressions."""

from __future__ import annotations

import uuid
from base64 import urlsafe_b64encode
from collections.abc import Generator
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import RefreshSession, RefreshTokenHistory
from app.models.identity import Role, User
from app.schemas.auth import LoginRequest, RegisterRequest, TokenResponse
from app.services.password import hash_password, password_needs_rehash, verify_password
from app.services.refresh import rotate_refresh_token
from app.services.sessions import create_session_and_refresh
from app.services.tokens import (
    create_access_token,
    decode_access_token,
    hash_refresh_token,
)


@pytest.fixture
def auth_settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"o" * 32,
    )


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _verified_user(session: Session) -> User:
    role = session.scalar(select(Role).where(Role.key == "customer"))
    if role is None:
        role = Role(key="customer", name="Customer")
        session.add(role)
        session.flush()
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


# ---------------------------------------------------------------------------
# Access-token TTL is centralized and pinned to 120 seconds
# ---------------------------------------------------------------------------


def test_access_token_ttl_is_centralized_and_stays_at_120_seconds(
    auth_settings: AuthSettings,
) -> None:
    assert auth_settings.access_token_ttl_seconds == 120
    token, expiry = create_access_token(
        uuid.uuid4(), uuid.uuid4(), auth_settings, now=1_000_000
    )
    claims = decode_access_token(token, auth_settings, now=1_000_001)
    assert expiry - claims["iat"] == 120
    # The public API contract must not drift from the service setting.
    assert TokenResponse.model_fields["expires_in"].default == 120


def test_auth_settings_requires_long_distinct_secrets_and_hs256(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("AUTH_JWT_ALGORITHM", raising=False)
    monkeypatch.setenv(
        "AUTH_MFA_ENCRYPTION_KEY", urlsafe_b64encode(b"m" * 32).decode("ascii")
    )
    monkeypatch.setenv("AUTH_JWT_SIGNING_SECRET", "too-short")
    monkeypatch.setenv("AUTH_OTP_HMAC_SECRET", "o" * 32)
    with pytest.raises(RuntimeError, match="at least 32 bytes"):
        AuthSettings.from_environment()

    monkeypatch.setenv("AUTH_JWT_SIGNING_SECRET", "s" * 32)
    monkeypatch.setenv("AUTH_OTP_HMAC_SECRET", "s" * 32)
    with pytest.raises(RuntimeError, match="must be different"):
        AuthSettings.from_environment()

    monkeypatch.setenv("AUTH_OTP_HMAC_SECRET", "o" * 32)
    monkeypatch.setenv("AUTH_JWT_ALGORITHM", "HS512")
    with pytest.raises(RuntimeError, match="Only HS256"):
        AuthSettings.from_environment()

    monkeypatch.setenv("AUTH_JWT_ALGORITHM", "HS256")
    settings = AuthSettings.from_environment()
    assert settings.jwt_algorithm == "HS256"
    assert settings.access_token_ttl_seconds == 120


# ---------------------------------------------------------------------------
# Refresh tokens: hash-only storage, no automatic expiry, rotation
# ---------------------------------------------------------------------------


def test_refresh_tokens_are_stored_as_hashes_only(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    user = _verified_user(db_session)
    refresh_session, raw_token = create_session_and_refresh(db_session, user)

    stored = db_session.scalars(
        select(RefreshTokenHistory).where(
            RefreshTokenHistory.refresh_session_id == refresh_session.id
        )
    ).all()
    assert len(stored) == 1
    assert stored[0].token_hash == hash_refresh_token(raw_token)
    assert stored[0].token_hash != raw_token
    assert raw_token not in stored[0].token_hash
    # Nothing anywhere in the row contains the raw token.
    assert raw_token not in repr(stored[0].__dict__)


def test_refresh_sessions_have_no_expiry_until_revoked(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    # Approved policy: refresh tokens never expire on their own; only logout,
    # logout-all or an explicit revocation ends them.
    assert "expires_at" not in RefreshSession.__table__.columns
    user = _verified_user(db_session)
    refresh_session, _ = create_session_and_refresh(db_session, user)
    assert refresh_session.revoked_at is None
    assert refresh_session.revoke_reason is None


def test_every_refresh_rotates_the_refresh_token(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    user = _verified_user(db_session)
    refresh_session, first = create_session_and_refresh(db_session, user)

    access_one, second, expires_one = rotate_refresh_token(
        db_session, first, auth_settings
    )
    db_session.flush()
    access_two, third, expires_two = rotate_refresh_token(
        db_session, second, auth_settings
    )
    db_session.flush()

    assert len({first, second, third}) == 3
    claims_one = decode_access_token(access_one, auth_settings)
    claims_two = decode_access_token(access_two, auth_settings)
    assert claims_one["sid"] == claims_two["sid"] == str(refresh_session.id)
    assert expires_one == claims_one["exp"]
    assert expires_two == claims_two["exp"]
    assert expires_one - claims_one["iat"] == 120
    assert expires_two - claims_two["iat"] == 120

    rows = db_session.scalars(
        select(RefreshTokenHistory)
        .where(RefreshTokenHistory.refresh_session_id == refresh_session.id)
        .order_by(RefreshTokenHistory.issued_at)
    ).all()
    assert [row.token_hash for row in rows] == [
        hash_refresh_token(first),
        hash_refresh_token(second),
        hash_refresh_token(third),
    ]
    assert rows[0].replaced_by_token_hash == hash_refresh_token(second)
    assert rows[1].replaced_by_token_hash == hash_refresh_token(third)
    assert rows[2].consumed_at is None


# ---------------------------------------------------------------------------
# Argon2id profile and password input limits
# ---------------------------------------------------------------------------


def test_argon2id_uses_the_approved_parameters() -> None:
    encoded = hash_password("correct-horse-battery-staple")
    scheme, version, parameters, salt, digest = encoded.split("$")[1:]
    assert scheme == "argon2id"
    assert version == "v=19"
    assert parameters == "m=65536,t=3,p=4"
    assert len(salt) > 0 and len(digest) > 0
    assert password_needs_rehash(encoded) is False


def test_password_requires_twelve_characters_and_preserves_exact_input() -> None:
    with pytest.raises(ValueError, match="at least 12 characters"):
        hash_password("a" * 11)

    encoded = hash_password("a" * 12)
    assert verify_password(encoded, "a" * 12)
    # Whitespace is significant: no trimming or case folding is applied.
    assert not verify_password(encoded, "a" * 12 + " ")


def test_unicode_passwords_are_hashed_without_silent_normalization() -> None:
    composed = "كلمة-مرور-قوية-café"
    encoded = hash_password(composed)
    assert verify_password(encoded, composed)
    # Decomposed form (e + combining acute) is a different byte sequence; the
    # service does not normalize Unicode, so they must not match. Unicode
    # normalization is a policy decision still pending approval.
    decomposed = "كلمة-مرور-قوية-cafe\u0301"
    assert not verify_password(encoded, decomposed)


def test_password_schema_bounds_input_length() -> None:
    valid_phone = "+962790000001"
    assert RegisterRequest(phone=valid_phone, password="a" * 256).password
    with pytest.raises(ValidationError):
        RegisterRequest(phone=valid_phone, password="a" * 257)
    with pytest.raises(ValidationError):
        RegisterRequest(phone=valid_phone, password="a" * 11)
    # Login accepts any non-empty length so that legacy/weak passwords still
    # fail verification instead of being rejected with a different error.
    assert LoginRequest(phone=valid_phone, password="a").password == "a"
    with pytest.raises(ValidationError):
        LoginRequest(phone=valid_phone, password="a" * 257)
    with pytest.raises(ValidationError):
        LoginRequest(phone=valid_phone, password="")


def test_password_hash_never_contains_the_plaintext() -> None:
    password = "correct-horse-battery-staple"
    encoded = hash_password(password)
    assert password not in encoded
    assert encoded.startswith("$argon2id$")
