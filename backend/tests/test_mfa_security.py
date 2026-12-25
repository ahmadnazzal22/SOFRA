from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.api.deps import get_current_user
from app.core.auth_settings import AuthSettings
from app.schemas.auth import MfaLoginRequest
from app.services.audit import record_event
from app.services.tokens import create_access_token


class FakeSession:
    def __init__(self, values: list[object]) -> None:
        self.values = iter(values)
        self.added = False
        self.committed = False
        self.rows: list[object] = []

    def scalar(self, _statement):
        return next(self.values)

    def add(self, row) -> None:
        self.added = True
        self.rows.append(row)

    def flush(self) -> None:
        pass

    def commit(self) -> None:
        self.committed = True


def _settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra",
        jwt_audience="sofra-api",
        otp_hmac_secret=b"o" * 32,
        mfa_encryption_key=b"m" * 32,
    )


def _admin_credentials(
    user_id: uuid.UUID, session_id: uuid.UUID, request_path: str = "/auth/admin/login"
) -> tuple[HTTPAuthorizationCredentials, object, object]:
    token, _ = create_access_token(user_id, session_id, _settings())
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    from unittest.mock import MagicMock

    from fastapi import Request
    request = MagicMock(spec=Request)
    request.url.path = request_path
    return credentials, request, request


def _request(request_path: str = "/auth/admin/login") -> object:
    from unittest.mock import MagicMock

    from fastapi import Request
    request = MagicMock(spec=Request)
    request.url.path = request_path
    return request


def test_admin_access_denied_until_session_is_mfa_verified() -> None:
    user = SimpleNamespace(
        global_role=SimpleNamespace(key="admin"), password_change_required=False
    )
    user_id, session_id = uuid.uuid4(), uuid.uuid4()
    session = FakeSession([user, False])
    credentials, request, _ = _admin_credentials(user_id, session_id)

    with pytest.raises(HTTPException) as error:
        get_current_user(request, credentials, session, _settings())

    assert error.value.status_code == 401
    assert error.value.detail == "Administrative MFA is required."


def test_admin_access_allowed_for_mfa_verified_session() -> None:
    user = SimpleNamespace(
        global_role=SimpleNamespace(key="admin"), password_change_required=False
    )
    user_id, session_id = uuid.uuid4(), uuid.uuid4()
    session = FakeSession([user, True, uuid.uuid4()])
    credentials, request, _ = _admin_credentials(user_id, session_id)

    assert (
        get_current_user(request, credentials, session, _settings())
        is user
    )


def test_customer_access_does_not_require_admin_mfa_flag() -> None:
    user = SimpleNamespace(
        global_role=SimpleNamespace(key="customer"), password_change_required=False
    )
    user_id, session_id = uuid.uuid4(), uuid.uuid4()
    session = FakeSession([user])
    credentials, request, _ = _admin_credentials(user_id, session_id, request_path="/auth/me")

    assert (
        get_current_user(request, credentials, session, _settings())
        is user
    )


def test_audit_rejects_nested_mfa_secret_fields() -> None:
    session = FakeSession([])

    with pytest.raises(ValueError, match="cannot contain credentials"):
        record_event(
            session,
            "auth.mfa.test",
            details={"metadata": [{"Provisioning_URI": "redacted"}]},
        )

    assert session.added is False


def test_mfa_login_schema_rejects_non_six_digit_codes() -> None:
    with pytest.raises(ValueError):
        MfaLoginRequest(challenge_token="x" * 40, code="??????")


def test_admin_password_login_returns_challenge_without_creating_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import auth as auth_service
    from app.services.mfa_auth import MfaLoginChallenge

    admin = SimpleNamespace(
        id=uuid.uuid4(),
        password_hash="argon2-hash",
        status="active",
        phone_verified_at=object(),
        global_role=SimpleNamespace(key="admin"),
        password_change_required=False,
    )
    session = FakeSession([admin])
    challenge = MfaLoginChallenge(token="opaque-challenge-token")
    monkeypatch.setattr(auth_service, "normalize_phone", lambda _phone: "+962790000000")
    monkeypatch.setattr(auth_service, "enforce_login_rate_limit", lambda *a, **k: None)
    monkeypatch.setattr(auth_service, "login_audit_details", lambda *a, **k: {})
    monkeypatch.setattr(auth_service, "verify_password", lambda *_: True)
    monkeypatch.setattr(auth_service, "password_needs_rehash", lambda _hash: False)
    monkeypatch.setattr(
        auth_service, "create_admin_login_challenge", lambda *_: challenge
    )
    monkeypatch.setattr(
        auth_service,
        "create_session_and_refresh",
        lambda *_a, **_k: pytest.fail("admin session issued before TOTP"),
    )
    monkeypatch.setattr(
        auth_service,
        "create_access_token",
        lambda *_a, **_k: pytest.fail("admin access token issued before TOTP"),
    )

    result = auth_service.login(session, "+962790000000", "password", _settings())

    assert result.challenge is challenge
    assert result.pair is None


def test_mfa_login_challenge_issues_session_only_after_valid_totp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time
    from datetime import datetime, timedelta, timezone

    from app.services import mfa_auth
    from app.services.mfa import (
        encrypt_totp_secret,
        generate_totp_secret,
        totp_code,
        verify_totp,
    )
    from app.services.mfa_auth import MfaLoginRejected, verify_admin_login_challenge

    key = b"m" * 32
    settings = _settings()
    secret = generate_totp_secret()
    challenge_token = "opaque-challenge-token"
    now = time.time()
    challenge = SimpleNamespace(
        token_hash=mfa_auth._hash_challenge(challenge_token),
        user_id=uuid.uuid4(),
        purpose="login",
        enrollment_request_id=None,
        consumed_at=None,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        blocked_until=None,
        failed_attempts=0,
    )
    user = SimpleNamespace(
        id=challenge.user_id,
        status="active",
        phone_verified_at=object(),
        global_role=SimpleNamespace(key="admin"),
    )
    credential = SimpleNamespace(
        encrypted_secret=encrypt_totp_secret(secret, key),
        last_used_counter=None,
        blocked_until=None,
        failed_attempts=0,
    )
    session = FakeSession([challenge, user, credential])
    issued: dict[str, bool] = {}
    monkeypatch.setattr(
        mfa_auth,
        "verify_totp",
        lambda actual_secret, actual_code, *, last_counter: verify_totp(
            actual_secret,
            actual_code,
            timestamp=now,
            last_counter=last_counter,
        ),
    )

    def create_session(_session, _user, *, mfa_verified=False):
        issued["mfa_verified"] = mfa_verified
        return SimpleNamespace(id=uuid.uuid4()), "refresh-token"

    monkeypatch.setattr(mfa_auth, "create_session_and_refresh", create_session)
    monkeypatch.setattr(
        mfa_auth, "create_access_token", lambda *_: ("access-token", int(now) + 120)
    )
    code = totp_code(secret, timestamp=now)

    result = verify_admin_login_challenge(session, challenge_token, code, settings)

    assert result.access_token == "access-token"
    assert issued["mfa_verified"] is True
    assert challenge.consumed_at is not None
    assert credential.last_used_counter is not None
    with pytest.raises(MfaLoginRejected):
        verify_admin_login_challenge(
            FakeSession([challenge]), challenge_token, code, settings
        )


def test_mfa_login_rejects_bad_totp_and_persists_rate_limit_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import datetime, timedelta, timezone

    from app.services import mfa_auth
    from app.services.mfa import encrypt_totp_secret, generate_totp_secret
    from app.services.mfa_auth import MfaLoginRejected, verify_admin_login_challenge

    settings = _settings()
    challenge = SimpleNamespace(
        token_hash=mfa_auth._hash_challenge("opaque-challenge-token"),
        user_id=uuid.uuid4(),
        purpose="login",
        enrollment_request_id=None,
        consumed_at=None,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        blocked_until=None,
        failed_attempts=0,
    )
    user = SimpleNamespace(
        id=challenge.user_id,
        status="active",
        phone_verified_at=object(),
        global_role=SimpleNamespace(key="admin"),
    )
    credential = SimpleNamespace(
        encrypted_secret=encrypt_totp_secret(generate_totp_secret(), b"m" * 32),
        last_used_counter=None,
        blocked_until=None,
        failed_attempts=0,
    )
    session = FakeSession([challenge, user, credential])
    monkeypatch.setattr(mfa_auth, "verify_totp", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        mfa_auth,
        "create_session_and_refresh",
        lambda *_a, **_k: pytest.fail("invalid TOTP must not create a session"),
    )

    with pytest.raises(MfaLoginRejected):
        verify_admin_login_challenge(
            session, "opaque-challenge-token", "000000", settings
        )

    assert challenge.failed_attempts == 1
    assert credential.failed_attempts == 1
    assert session.committed is True


def test_mfa_approval_requires_a_distinct_enrolled_admin() -> None:
    from datetime import datetime, timedelta, timezone

    from app.services.mfa_enrollment import (
        MfaEnrollmentRejected,
        decide_admin_mfa_enrollment,
    )

    requester_id, target_id, approver_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    request = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=target_id,
        requested_by_user_id=requester_id,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        approved_at=None,
        rejected_at=None,
        activated_at=None,
    )
    approver = SimpleNamespace(id=approver_id)
    session = FakeSession([approver, object(), request])

    decide_admin_mfa_enrollment(session, request.id, approver_id, approve=True)

    assert request.approved_by_user_id == approver_id
    assert request.approved_at is not None

    self_approval = SimpleNamespace(
        id=uuid.uuid4(),
        user_id=target_id,
        requested_by_user_id=approver_id,
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        approved_at=None,
        rejected_at=None,
        activated_at=None,
    )
    with pytest.raises(MfaEnrollmentRejected):
        decide_admin_mfa_enrollment(
            FakeSession([approver, object(), self_approval]),
            self_approval.id,
            approver_id,
            approve=True,
        )


def test_mfa_challenge_storage_uses_only_a_digest() -> None:
    import hashlib

    from app.models.authentication import AdminMfaLoginChallenge
    from app.services.mfa_auth import create_admin_login_challenge

    user_id = uuid.uuid4()
    credential = SimpleNamespace(user_id=user_id, blocked_until=None, failed_attempts=0)
    session = FakeSession([credential, 0])

    challenge = create_admin_login_challenge(session, user_id)

    row = next(
        item for item in session.rows if isinstance(item, AdminMfaLoginChallenge)
    )
    assert row.token_hash == hashlib.sha256(challenge.token.encode()).hexdigest()
    assert row.token_hash != challenge.token


def test_mfa_challenge_creation_is_rate_limited() -> None:
    from app.services.mfa_auth import MfaLoginRateLimited, create_admin_login_challenge

    user_id = uuid.uuid4()
    credential = SimpleNamespace(user_id=user_id, blocked_until=None, failed_attempts=0)

    with pytest.raises(MfaLoginRateLimited):
        create_admin_login_challenge(FakeSession([credential, 5]), user_id)


def test_approved_enrollment_activates_mfa_before_issuing_admin_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time
    from datetime import datetime, timedelta, timezone

    from app.models.authentication import AdminMfaCredential
    from app.services import mfa_auth
    from app.services.mfa import (
        encrypt_totp_secret,
        generate_totp_secret,
        totp_code,
        verify_totp,
    )
    from app.services.mfa_auth import verify_admin_login_challenge

    user_id = uuid.uuid4()
    request_id = uuid.uuid4()
    secret = generate_totp_secret()
    now = time.time()
    instant = datetime.now(timezone.utc)
    request = SimpleNamespace(
        id=request_id,
        user_id=user_id,
        encrypted_secret=encrypt_totp_secret(secret, b"m" * 32),
        last_used_counter=None,
        replaces_existing=False,
        approved_at=instant,
        rejected_at=None,
        activated_at=None,
        expires_at=instant + timedelta(minutes=10),
        failed_attempts=0,
    )
    challenge_token = "enrollment-challenge-token"
    challenge = SimpleNamespace(
        token_hash=mfa_auth._hash_challenge(challenge_token),
        user_id=user_id,
        purpose="enrollment",
        enrollment_request_id=request_id,
        consumed_at=None,
        expires_at=instant + timedelta(minutes=5),
        blocked_until=None,
        failed_attempts=0,
    )
    user = SimpleNamespace(
        id=user_id,
        status="active",
        phone_verified_at=instant,
        global_role=SimpleNamespace(key="admin"),
    )
    session = FakeSession([challenge, user, None, request])
    issued: dict[str, bool] = {}
    monkeypatch.setattr(
        mfa_auth,
        "verify_totp",
        lambda actual_secret, actual_code, *, last_counter: verify_totp(
            actual_secret, actual_code, timestamp=now, last_counter=last_counter
        ),
    )
    monkeypatch.setattr(
        mfa_auth,
        "create_session_and_refresh",
        lambda _s, _u, *, mfa_verified=False: (
            issued.update(mfa_verified=mfa_verified)
            or SimpleNamespace(id=uuid.uuid4()),
            "refresh-token",
        ),
    )
    monkeypatch.setattr(
        mfa_auth, "create_access_token", lambda *_: ("access-token", int(now) + 120)
    )

    result = verify_admin_login_challenge(
        session, challenge_token, totp_code(secret, timestamp=now), _settings()
    )

    assert result.access_token == "access-token"
    assert issued["mfa_verified"] is True
    assert request.activated_at is not None
    assert request.last_used_counter is not None
    assert any(isinstance(row, AdminMfaCredential) for row in session.rows)
