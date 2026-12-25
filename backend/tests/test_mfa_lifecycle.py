from __future__ import annotations

import hashlib
import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import (
    AdminMfaCredential,
    AdminMfaEnrollmentRequest,
    AdminMfaLoginChallenge,
    RefreshSession,
)
from app.models.identity import Role, User
from app.services.mfa import (
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    totp_code,
)
from app.services.mfa_auth import (
    MAX_FAILED_ATTEMPTS,
    MfaLoginChallenge,
    MfaLoginRateLimited,
    MfaLoginRejected,
    create_admin_enrollment_login_challenge,
    create_admin_login_challenge,
    verify_admin_login_challenge,
)
from app.services.mfa_enrollment import (
    MfaEnrollmentRejected,
    activate_admin_mfa_replacement,
    decide_admin_mfa_enrollment,
    request_admin_mfa_enrollment,
)
from app.services.password import hash_password


@pytest.fixture
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra",
        jwt_audience="sofra-api",
        otp_hmac_secret=b"o" * 32,
        mfa_encryption_key=b"m" * 32,
    )


def _admins(session: Session, count: int) -> list[User]:
    role = session.scalar(select(Role).where(Role.key == "admin"))
    if role is None:
        role = Role(key="admin", name="Administrator")
        session.add(role)
        session.flush()
    password_hash = hash_password("test-mfa-password")
    users = [
        User(
            phone_e164=f"+96279{uuid.uuid4().int % 10**8:08d}",
            password_hash=password_hash,
            role_id=role.id,
            status="active",
            phone_verified_at=datetime.now(timezone.utc),
        )
        for _ in range(count)
    ]
    session.add_all(users)
    session.flush()
    return users


def _add_credential(session: Session, user: User, secret: str | None = None) -> str:
    secret = secret or generate_totp_secret()
    session.add(
        AdminMfaCredential(
            user_id=user.id,
            encrypted_secret=encrypt_totp_secret(secret, b"m" * 32),
        )
    )
    session.flush()
    return secret


def _request_enrollment(
    session: Session,
    target: User,
    requester: User,
    *,
    replaces_existing: bool = False,
) -> tuple[AdminMfaEnrollmentRequest, str]:
    setup = request_admin_mfa_enrollment(
        session,
        target.id,
        requester.id,
        _settings(),
        replaces_existing=replaces_existing,
    )
    request = session.get(AdminMfaEnrollmentRequest, setup.request_id)
    assert request is not None
    secret = parse_qs(urlparse(setup.provisioning_uri).query)["secret"][0]
    return request, secret


def test_rejected_enrollment_cannot_be_used_or_approved(
    db_session: Session,
) -> None:
    requester, target, approver = _admins(db_session, 3)
    _add_credential(db_session, requester)
    _add_credential(db_session, approver)
    request, _secret = _request_enrollment(db_session, target, requester)

    decide_admin_mfa_enrollment(db_session, request.id, approver.id, approve=False)
    db_session.commit()

    assert request.rejected_at is not None
    with pytest.raises(MfaLoginRejected):
        create_admin_enrollment_login_challenge(db_session, target.id)
    with pytest.raises(MfaEnrollmentRejected):
        decide_admin_mfa_enrollment(db_session, request.id, approver.id, approve=True)


def test_expired_enrollment_cannot_be_approved_or_used_for_login(
    db_session: Session,
) -> None:
    requester, target, approver = _admins(db_session, 3)
    _add_credential(db_session, requester)
    _add_credential(db_session, approver)
    request, _secret = _request_enrollment(db_session, target, requester)
    expired_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    request.requested_at = expired_at - timedelta(seconds=1)
    request.expires_at = expired_at
    db_session.flush()
    db_session.commit()

    with pytest.raises(MfaEnrollmentRejected):
        decide_admin_mfa_enrollment(db_session, request.id, approver.id, approve=True)
    with pytest.raises(MfaLoginRejected):
        create_admin_enrollment_login_challenge(db_session, target.id)


@pytest.mark.parametrize("approver_kind", ["target", "requester"])
def test_enrollment_target_and_requester_cannot_approve_their_own_request(
    db_session: Session, approver_kind: str
) -> None:
    requester, target, _other_admin = _admins(db_session, 3)
    _add_credential(db_session, requester)
    _add_credential(db_session, target)
    request, _secret = _request_enrollment(
        db_session, target, requester, replaces_existing=True
    )
    approver = target if approver_kind == "target" else requester

    with pytest.raises(MfaEnrollmentRejected):
        decide_admin_mfa_enrollment(db_session, request.id, approver.id, approve=True)

    assert request.approved_at is None


def test_initial_enrollment_activation_revokes_old_sessions(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import auth as auth_service

    requester, target, approver = _admins(db_session, 3)
    _add_credential(db_session, requester)
    _add_credential(db_session, approver)
    request, secret = _request_enrollment(db_session, target, requester)

    decide_admin_mfa_enrollment(db_session, request.id, approver.id, approve=True)
    db_session.commit()

    prior_session = RefreshSession(user_id=target.id, mfa_verified=False)
    db_session.add(prior_session)
    db_session.flush()

    monkeypatch.setattr(
        auth_service, "enforce_login_rate_limit", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(auth_service, "login_audit_details", lambda *args, **kwargs: {})
    login_result = auth_service.login(
        db_session, target.phone_e164, "test-mfa-password", _settings()
    )
    assert isinstance(login_result, MfaLoginChallenge)

    result = verify_admin_login_challenge(
        db_session,
        login_result.token,
        totp_code(secret),
        _settings(),
    )

    credential = db_session.get(AdminMfaCredential, target.id)
    assert credential is not None
    assert decrypt_totp_secret(credential.encrypted_secret, b"m" * 32) == secret
    assert request.activated_at is not None
    db_session.refresh(prior_session)
    assert prior_session.revoked_at is not None
    assert prior_session.revoke_reason == "new_login"
    activated_session = db_session.get(RefreshSession, result.session_id)
    assert activated_session is not None
    assert activated_session.mfa_verified is True


def test_approved_replacement_activates_new_totp_and_revokes_old_sessions(
    db_session: Session,
) -> None:
    requester, target, approver = _admins(db_session, 3)
    _add_credential(db_session, requester)
    old_secret = _add_credential(db_session, target)
    _add_credential(db_session, approver)
    request, new_secret = _request_enrollment(
        db_session, target, requester, replaces_existing=True
    )
    decide_admin_mfa_enrollment(db_session, request.id, approver.id, approve=True)
    db_session.commit()

    prior_session = RefreshSession(user_id=target.id, mfa_verified=True)
    db_session.add(prior_session)
    db_session.flush()
    result = activate_admin_mfa_replacement(
        db_session, request.id, target, totp_code(new_secret), _settings()
    )

    credential = db_session.get(AdminMfaCredential, target.id)
    assert credential is not None
    assert decrypt_totp_secret(credential.encrypted_secret, b"m" * 32) == new_secret
    assert new_secret != old_secret
    assert request.activated_at is not None
    db_session.refresh(prior_session)
    assert prior_session.revoked_at is not None
    assert prior_session.revoke_reason == "mfa_replaced"
    activated_session = db_session.get(RefreshSession, result.session_id)
    assert activated_session is not None
    assert activated_session.mfa_verified is True


def test_expired_login_challenge_is_rejected_without_issuing_a_session(
    db_session: Session,
) -> None:
    user = _admins(db_session, 1)[0]
    secret = _add_credential(db_session, user)
    challenge = create_admin_login_challenge(db_session, user.id)
    row = db_session.scalar(
        select(AdminMfaLoginChallenge).where(
            AdminMfaLoginChallenge.token_hash
            == hashlib.sha256(challenge.token.encode()).hexdigest()
        )
    )
    assert row is not None
    expired_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    row.created_at = expired_at - timedelta(seconds=1)
    row.expires_at = expired_at
    db_session.flush()

    with pytest.raises(MfaLoginRejected):
        verify_admin_login_challenge(
            db_session, challenge.token, totp_code(secret), _settings()
        )

    assert (
        db_session.scalar(
            select(RefreshSession.id).where(RefreshSession.user_id == user.id)
        )
        is None
    )


def test_totp_cannot_be_reused_across_distinct_login_challenges(
    db_session: Session,
) -> None:
    user = _admins(db_session, 1)[0]
    secret = _add_credential(db_session, user)
    first = create_admin_login_challenge(db_session, user.id)
    second = create_admin_login_challenge(db_session, user.id)
    code = totp_code(secret)

    verify_admin_login_challenge(db_session, first.token, code, _settings())
    with pytest.raises(MfaLoginRejected):
        verify_admin_login_challenge(db_session, second.token, code, _settings())

    assert (
        db_session.scalar(
            select(RefreshSession.id).where(RefreshSession.user_id == user.id)
        )
        is not None
    )
    assert (
        db_session.scalar(
            select(AdminMfaLoginChallenge.consumed_at).where(
                AdminMfaLoginChallenge.token_hash
                == hashlib.sha256(second.token.encode()).hexdigest()
            )
        )
        is None
    )


def test_failed_attempt_limit_locks_and_expired_lockout_allows_login(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import mfa_auth

    user = _admins(db_session, 1)[0]
    secret = _add_credential(db_session, user)
    challenge = create_admin_login_challenge(db_session, user.id)
    monkeypatch.setattr(mfa_auth, "verify_totp", lambda *args, **kwargs: None)

    for attempt in range(MAX_FAILED_ATTEMPTS):
        expected_error = (
            MfaLoginRateLimited
            if attempt == MAX_FAILED_ATTEMPTS - 1
            else MfaLoginRejected
        )
        with pytest.raises(expected_error):
            verify_admin_login_challenge(
                db_session, challenge.token, "000000", _settings()
            )

    credential = db_session.get(AdminMfaCredential, user.id)
    assert credential is not None
    assert credential.failed_attempts == MAX_FAILED_ATTEMPTS
    assert credential.blocked_until is not None
    with pytest.raises(MfaLoginRateLimited):
        create_admin_login_challenge(db_session, user.id)

    expired = datetime.now(timezone.utc) - timedelta(seconds=1)
    credential.blocked_until = expired
    db_session.flush()
    next_challenge = create_admin_login_challenge(db_session, user.id)
    assert credential.failed_attempts == 0
    monkeypatch.undo()

    result = verify_admin_login_challenge(
        db_session, next_challenge.token, totp_code(secret), _settings()
    )
    assert result.access_token
    assert credential.blocked_until is None


def test_protected_api_routes_reject_admin_session_without_mfa_flag(
    db_session: Session,
) -> None:
    from app.api.deps import get_auth_settings, get_db
    from app.main import app
    from app.services.tokens import create_access_token

    user = _admins(db_session, 1)[0]
    _add_credential(db_session, user)
    refresh_session = RefreshSession(user_id=user.id, mfa_verified=False)
    db_session.add(refresh_session)
    db_session.flush()
    access_token, _expires_at = create_access_token(
        user.id, refresh_session.id, _settings()
    )

    def override_db() -> Generator[Session, None, None]:
        yield db_session

    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_auth_settings] = _settings
    try:
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {access_token}"}
            admin_response = client.get("/admin/invitations", headers=headers)
            enrollment_response = client.post(
                "/auth/mfa/enrollment-requests",
                headers=headers,
                json={"target_user_id": str(user.id), "replaces_existing": False},
            )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)

    assert admin_response.status_code == 401
    assert enrollment_response.status_code == 401
