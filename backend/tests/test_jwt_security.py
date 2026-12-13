"""M12 — JWT (manual HS256) security review regressions (sofra_test).

The access token is implemented by hand in ``app/services/tokens.py``; these
tests pin every rejection rule the review depends on: algorithm pinning,
signature verification, ``exp``/``iat``/``sub``/``sid`` handling, issuer and
audience checks, and the database-backed session state checked for every
protected request.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
from collections.abc import Generator
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.auth_settings import AuthSettings
from app.models.identity import Role, User
from app.services.password import hash_password
from app.services.sessions import create_session_and_refresh
from app.services.tokens import InvalidToken, create_access_token, decode_access_token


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


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _sign(
    header: dict[str, object],
    claims: dict[str, object],
    secret: bytes,
    digest=hashlib.sha256,
) -> str:
    encoded_header = _b64(json.dumps(header, separators=(",", ":")).encode())
    encoded_claims = _b64(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{encoded_header}.{encoded_claims}"
    signature = hmac.new(secret, signing_input.encode("ascii"), digest).digest()
    return f"{signing_input}.{_b64(signature)}"


def _claims(settings: AuthSettings, **overrides: object) -> dict[str, object]:
    claims: dict[str, object] = {
        "sub": str(uuid.uuid4()),
        "sid": str(uuid.uuid4()),
        "iat": 1000,
        "exp": 1120,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    claims.update(overrides)
    return claims


def _header(**overrides: object) -> dict[str, object]:
    header: dict[str, object] = {"alg": "HS256", "typ": "JWT"}
    header.update(overrides)
    return header


# ---------------------------------------------------------------------------
# Accept path and lifetime boundaries
# ---------------------------------------------------------------------------


def test_well_formed_token_is_accepted_until_its_last_valid_second(
    auth_settings: AuthSettings,
) -> None:
    user_id, session_id = uuid.uuid4(), uuid.uuid4()
    token, expiry = create_access_token(user_id, session_id, auth_settings, now=1000)
    assert expiry == 1120
    claims = decode_access_token(token, auth_settings, now=1000)
    assert claims["sub"] == str(user_id)
    assert claims["sid"] == str(session_id)
    assert claims["iss"] == auth_settings.jwt_issuer
    assert claims["aud"] == auth_settings.jwt_audience
    assert claims["exp"] - claims["iat"] == auth_settings.access_token_ttl_seconds
    assert decode_access_token(token, auth_settings, now=1119)["exp"] == 1120


def test_expired_token_is_rejected(auth_settings: AuthSettings) -> None:
    token, _ = create_access_token(uuid.uuid4(), uuid.uuid4(), auth_settings, now=1000)
    with pytest.raises(InvalidToken):
        decode_access_token(token, auth_settings, now=1120)


# ---------------------------------------------------------------------------
# Algorithm pinning and signature verification
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "header",
    [
        {"alg": "none", "typ": "JWT"},
        {"alg": "HS512", "typ": "JWT"},
        {"alg": "hs256", "typ": "JWT"},
        {"alg": "RS256", "typ": "JWT"},
        {"alg": "HS256", "typ": "jwt"},
        {"alg": "HS256"},
        {"typ": "JWT"},
    ],
)
def test_unapproved_headers_are_rejected(
    auth_settings: AuthSettings, header: dict[str, object]
) -> None:
    token = _sign(header, _claims(auth_settings), auth_settings.jwt_signing_secret)
    with pytest.raises(InvalidToken):
        decode_access_token(token, auth_settings, now=1001)


def test_unsigned_alg_none_token_is_rejected(auth_settings: AuthSettings) -> None:
    encoded_header = _b64(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    encoded_claims = _b64(json.dumps(_claims(auth_settings)).encode())
    with pytest.raises(InvalidToken):
        decode_access_token(
            f"{encoded_header}.{encoded_claims}.", auth_settings, now=1001
        )


def test_token_signed_with_a_different_secret_is_rejected(
    auth_settings: AuthSettings,
) -> None:
    token = _sign(_header(), _claims(auth_settings), b"k" * 32)
    with pytest.raises(InvalidToken):
        decode_access_token(token, auth_settings, now=1001)


def test_hs512_signature_is_rejected_even_when_cryptographically_valid(
    auth_settings: AuthSettings,
) -> None:
    token = _sign(
        _header(alg="HS512"),
        _claims(auth_settings),
        auth_settings.jwt_signing_secret,
        hashlib.sha512,
    )
    with pytest.raises(InvalidToken):
        decode_access_token(token, auth_settings, now=1001)


def test_tampered_claims_are_rejected(auth_settings: AuthSettings) -> None:
    token, _ = create_access_token(uuid.uuid4(), uuid.uuid4(), auth_settings, now=1000)
    header_part, claims_part, signature_part = token.split(".")
    forged_claims = _b64(
        json.dumps(_claims(auth_settings, iat=1000, exp=999999)).encode()
    )
    with pytest.raises(InvalidToken):
        decode_access_token(
            f"{header_part}.{forged_claims}.{signature_part}", auth_settings, now=1001
        )
    forged_header = _b64(json.dumps({"alg": "HS256", "typ": "JWX"}).encode())
    with pytest.raises(InvalidToken):
        decode_access_token(
            f"{forged_header}.{claims_part}.{signature_part}", auth_settings, now=1001
        )


# ---------------------------------------------------------------------------
# Claim semantics
# ---------------------------------------------------------------------------


def test_signature_valid_token_with_an_extended_ttl_is_rejected(
    auth_settings: AuthSettings,
) -> None:
    # A token whose exp is far beyond the approved 120s lifetime is refused
    # even though its signature checks out (defence against TTL drift).
    token = _sign(
        _header(),
        _claims(auth_settings, iat=1000, exp=1000 + 3600),
        auth_settings.jwt_signing_secret,
    )
    with pytest.raises(InvalidToken):
        decode_access_token(token, auth_settings, now=1001)


def test_token_whose_ttl_was_shortened_is_rejected(auth_settings: AuthSettings) -> None:
    token = _sign(
        _header(),
        _claims(auth_settings, iat=1000, exp=1050),
        auth_settings.jwt_signing_secret,
    )
    with pytest.raises(InvalidToken):
        decode_access_token(token, auth_settings, now=1001)


def test_future_issued_at_is_rejected_beyond_clock_skew(
    auth_settings: AuthSettings,
) -> None:
    clock = 2000
    skewed = _sign(
        _header(),
        _claims(auth_settings, iat=clock + 31, exp=clock + 31 + 120),
        auth_settings.jwt_signing_secret,
    )
    with pytest.raises(InvalidToken):
        decode_access_token(skewed, auth_settings, now=clock)
    within_skew = _sign(
        _header(),
        _claims(auth_settings, iat=clock + 30, exp=clock + 30 + 120),
        auth_settings.jwt_signing_secret,
    )
    assert (
        decode_access_token(within_skew, auth_settings, now=clock)["iat"] == clock + 30
    )


def test_wrong_issuer_or_audience_is_rejected(auth_settings: AuthSettings) -> None:
    for override in (
        {"iss": "another-service"},
        {"aud": "another-api"},
        {"iss": None},
        {"aud": None},
    ):
        token = _sign(
            _header(),
            _claims(auth_settings, **override),
            auth_settings.jwt_signing_secret,
        )
        with pytest.raises(InvalidToken):
            decode_access_token(token, auth_settings, now=1001)


@pytest.mark.parametrize(
    "overrides",
    [
        {"sub": None},
        {"sub": "not-a-uuid"},
        {"sub": ""},
        {"sid": None},
        {"sid": "not-a-uuid"},
        {"exp": "1120"},
        {"iat": 1000.0},
        {"exp": True},
    ],
)
def test_malformed_identity_or_numeric_claims_are_rejected(
    auth_settings: AuthSettings, overrides: dict[str, object]
) -> None:
    token = _sign(
        _header(), _claims(auth_settings, **overrides), auth_settings.jwt_signing_secret
    )
    with pytest.raises(InvalidToken):
        decode_access_token(token, auth_settings, now=1001)


@pytest.mark.parametrize(
    "token",
    [
        "",
        "a" * 9000,
        "two.parts",
        "one.two.three.four",
        "!!!.???.***",
        f"{_b64(b'not-json')}.{_b64(b'{}')}.",
        f"{_b64(b'[]')}.{_b64(b'[]')}.",
    ],
)
def test_structurally_invalid_tokens_are_rejected(
    auth_settings: AuthSettings, token: str
) -> None:
    with pytest.raises(InvalidToken):
        decode_access_token(token, auth_settings, now=1001)


# ---------------------------------------------------------------------------
# Database-backed session state for protected requests
# ---------------------------------------------------------------------------


def _customer_role(session: Session) -> Role:
    role = session.scalar(select(Role).where(Role.key == "customer"))
    if role is None:
        role = Role(key="customer", name="Customer")
        session.add(role)
        session.flush()
    return role


def _verified_user(session: Session) -> User:
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=None,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    user.role_id = _customer_role(session).id
    session.add(user)
    session.flush()
    return user


def _credentials(token: str) -> HTTPAuthorizationCredentials:
    return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)


def test_valid_token_with_an_active_session_is_accepted(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    user = _verified_user(db_session)
    refresh_session, _ = create_session_and_refresh(db_session, user)
    token, _ = create_access_token(user.id, refresh_session.id, auth_settings)
    assert (
        get_current_user(_credentials(token), db_session, auth_settings).id == user.id
    )


def test_token_is_rejected_once_the_session_is_revoked(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    user = _verified_user(db_session)
    refresh_session, _ = create_session_and_refresh(db_session, user)
    token, _ = create_access_token(user.id, refresh_session.id, auth_settings)
    refresh_session.revoked_at = datetime.now(timezone.utc)
    refresh_session.revoke_reason = "logout"
    db_session.flush()

    with pytest.raises(HTTPException) as error:
        get_current_user(_credentials(token), db_session, auth_settings)
    assert error.value.status_code == 401


def test_token_is_rejected_when_the_user_is_suspended(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    user = _verified_user(db_session)
    refresh_session, _ = create_session_and_refresh(db_session, user)
    token, _ = create_access_token(user.id, refresh_session.id, auth_settings)
    user.status = "suspended"
    db_session.flush()

    with pytest.raises(HTTPException) as error:
        get_current_user(_credentials(token), db_session, auth_settings)
    assert error.value.status_code == 401


def test_token_cannot_borrow_another_users_session(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    first = _verified_user(db_session)
    second = _verified_user(db_session)
    other_session, _ = create_session_and_refresh(db_session, second)
    token, _ = create_access_token(first.id, other_session.id, auth_settings)

    with pytest.raises(HTTPException) as error:
        get_current_user(_credentials(token), db_session, auth_settings)
    assert error.value.status_code == 401


def test_missing_bearer_credentials_are_rejected(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    with pytest.raises(HTTPException) as error:
        get_current_user(None, db_session, auth_settings)
    assert error.value.status_code == 401
    assert error.value.headers == {"WWW-Authenticate": "Bearer"}
