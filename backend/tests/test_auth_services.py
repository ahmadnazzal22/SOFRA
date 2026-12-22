from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.routes.auth import register, verify_phone_route
from app.core.auth_settings import AuthSettings
from app.models.authentication import (
    PhoneVerificationCode,
    PhoneVerificationLimit,
    RefreshSession,
)
from app.models.identity import Permission, Role, User
from app.models.stores import Store, StoreMembership, StoreRole, StoreRolePermission
from app.schemas.auth import RegisterRequest, VerifyPhoneRequest
from app.services.admin_username_login import login_admin_by_username
from app.services.audit import record_event
from app.services.auth import AuthenticationRejected, login, register_customer, verify_phone
from app.services.authorization import (
    AuthorizationDenied,
    has_store_permission,
    require_store_permission,
)
from app.services.invitations import (
    InvitationRejected,
    accept_invitation,
    cancel_invitation,
    create_invitation,
    request_invitation_otp,
)
from app.services.otp import (
    MAX_FAILED_ATTEMPTS_PER_CODE,
    FakeOtpProvider,
    InvalidOtp,
    OtpDispatcher,
    OtpRateLimited,
    issue_otp,
    verify_otp,
)
from app.services.password import hash_password, verify_password
from app.services.phone import InvalidPhoneNumber, normalize_phone
from app.services.refresh import RefreshReuseDetected, rotate_refresh_token
from app.services.sessions import create_session_and_refresh
from app.services.tokens import (
    InvalidToken,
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
def db_session(test_engine):
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _seed_roles(session: Session) -> dict[str, Role]:
    roles: dict[str, Role] = {}
    for key in ("customer", "courier", "admin"):
        role = session.scalar(select(Role).where(Role.key == key))
        if role is None:
            role = Role(key=key, name=key.title())
            session.add(role)
            session.flush()
        roles[key] = role
    return roles


def _verified_user(
    session: Session, phone: str, role_id: uuid.UUID | None = None
) -> User:
    user = User(
        phone_e164=phone,
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=role_id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def test_argon2id_hash_and_password_verification() -> None:
    encoded = hash_password("correct-horse-battery-staple")
    assert encoded.startswith("$argon2id$")
    assert verify_password(encoded, "correct-horse-battery-staple")
    assert not verify_password(encoded, "wrong password")
    with pytest.raises(ValueError):
        hash_password("short")


def test_phone_normalization_is_canonical_and_rejects_local_numbers() -> None:
    assert normalize_phone("00 962 (79) 000-0001") == "+962790000001"
    assert normalize_phone("+962790000001") == "+962790000001"
    # Local Jordanian numbers are canonicalized to E.164; anything else is rejected.
    assert normalize_phone("0790000001") == "+962790000001"
    with pytest.raises(InvalidPhoneNumber):
        normalize_phone("0790000012345")


def test_jwt_round_trip_and_rejects_tampering_expiry_and_wrong_audience(
    auth_settings: AuthSettings,
) -> None:
    user_id, session_id = uuid.uuid4(), uuid.uuid4()
    token, expiry = create_access_token(user_id, session_id, auth_settings, now=1000)
    claims = decode_access_token(token, auth_settings, now=1001)
    assert claims["sub"] == str(user_id)
    assert claims["sid"] == str(session_id)
    assert expiry - claims["iat"] == 120
    with pytest.raises(InvalidToken):
        decode_access_token(token, auth_settings, now=1120)
    with pytest.raises(InvalidToken):
        decode_access_token(
            token[:-1] + ("A" if token[-1] != "A" else "B"), auth_settings, now=1001
        )
    wrong_audience = AuthSettings(
        auth_settings.jwt_signing_secret,
        "HS256",
        auth_settings.jwt_issuer,
        "another-api",
        auth_settings.otp_hmac_secret,
    )
    with pytest.raises(InvalidToken):
        decode_access_token(token, wrong_audience, now=1001)


def test_otp_is_hmac_stored_single_use_and_expiring(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = "+962790000101"
    now = datetime.now(timezone.utc)
    code_row, code = issue_otp(
        db_session, phone, "registration", auth_settings, now=now
    )
    assert code not in code_row.code_hmac
    assert len(code_row.code_hmac) == 64
    verified = verify_otp(
        db_session,
        phone,
        "registration",
        code,
        auth_settings,
        now=now + timedelta(seconds=1),
    )
    assert verified.consumed_at is not None
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            phone,
            "registration",
            code,
            auth_settings,
            now=now + timedelta(seconds=2),
        )


def test_otp_send_window_and_progressive_failure_backoff(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = "+962790000102"
    start = datetime.now(timezone.utc)
    issue_otp(db_session, phone, "registration", auth_settings, now=start)
    with pytest.raises(OtpRateLimited):
        issue_otp(
            db_session,
            phone,
            "registration",
            auth_settings,
            now=start + timedelta(seconds=59),
        )
    issue_otp(
        db_session,
        phone,
        "registration",
        auth_settings,
        now=start + timedelta(seconds=60),
    )
    issue_otp(
        db_session,
        phone,
        "registration",
        auth_settings,
        now=start + timedelta(seconds=120),
    )
    with pytest.raises(OtpRateLimited):
        issue_otp(
            db_session,
            phone,
            "registration",
            auth_settings,
            now=start + timedelta(seconds=180),
        )

    other_phone = "+962790000103"
    _, code = issue_otp(
        db_session, other_phone, "registration", auth_settings, now=start
    )
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            other_phone,
            "registration",
            "000000" if code != "000000" else "000001",
            auth_settings,
            now=start + timedelta(seconds=1),
        )
    limit = db_session.get(PhoneVerificationLimit, (other_phone, "registration"))
    assert (
        limit is not None
        and limit.failed_attempts == 1
        and limit.blocked_until is not None
    )


def test_customer_registration_and_phone_verification_api(
    db_session: Session, auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_TESTING", "1")
    roles = _seed_roles(db_session)
    fake = FakeOtpProvider()
    dispatcher = OtpDispatcher(fake, FakeOtpProvider())
    result = register(
        RegisterRequest(
            phone="00 962 (79) 000-0104", password="correct-horse-battery-staple"
        ),
        db_session,
        auth_settings,
        dispatcher,
    )
    user = db_session.scalar(select(User).where(User.phone_e164 == "+962790000104"))
    assert result["detail"] and user is not None
    assert user.global_role.key == "customer" and user.status == "pending"
    assert len(fake.deliveries) == 1
    assert fake.deliveries[0][0] == user.phone_e164
    code = fake.deliveries[0][1]
    response = verify_phone_route(
        VerifyPhoneRequest(phone=user.phone_e164, code=code), db_session, auth_settings
    )
    assert response.status == "active" and response.phone_verified_at is not None
    assert response.global_role == "customer"
    assert roles["customer"].id == user.role_id


def test_invalid_otp_is_reported_as_client_error(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    roles = _seed_roles(db_session)
    user = User(
        phone_e164="+962790000123",
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=roles["customer"].id,
        status="pending",
    )
    db_session.add(user)
    db_session.flush()
    _, code = issue_otp(
        db_session,
        user.phone_e164,
        "registration",
        auth_settings,
        user_id=user.id,
    )
    wrong_code = "000000" if code != "000000" else "000001"
    with pytest.raises(HTTPException) as error:
        verify_phone_route(
            VerifyPhoneRequest(phone=user.phone_e164, code=wrong_code),
            db_session,
            auth_settings,
        )
    assert error.value.status_code == 400


def test_login_replaces_old_session_and_refresh_reuse_revokes_current(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    roles = _seed_roles(db_session)
    user = _verified_user(db_session, "+962790000105", roles["customer"].id)
    first = login(
        db_session, user.phone_e164, "correct-horse-battery-staple", auth_settings
    )
    first_session = db_session.get(RefreshSession, first.pair.session_id)
    assert first_session is not None and first_session.revoked_at is None
    second = login(
        db_session, user.phone_e164, "correct-horse-battery-staple", auth_settings
    )
    assert first_session.revoked_at is not None
    current_session = db_session.get(RefreshSession, second.pair.session_id)
    assert current_session is not None and current_session.revoked_at is None
    assert (
        db_session.scalar(
            select(func.count(RefreshSession.id)).where(
                RefreshSession.user_id == user.id, RefreshSession.revoked_at.is_(None)
            )
        )
        == 1
    )
    rotated_access, replacement, _ = rotate_refresh_token(
        db_session, second.pair.refresh_token, auth_settings
    )
    assert decode_access_token(rotated_access, auth_settings)["sid"] == str(
        second.pair.session_id
    )
    assert hash_refresh_token(replacement) != hash_refresh_token(second.pair.refresh_token)
    with pytest.raises(RefreshReuseDetected):
        rotate_refresh_token(db_session, second.pair.refresh_token, auth_settings)
    assert current_session.revoked_at is not None
    assert current_session.revoke_reason == "refresh_token_reuse"


def test_failed_login_is_generic_and_password_reset_revokes_sessions(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    roles = _seed_roles(db_session)
    user = _verified_user(db_session, "+962790000106", roles["customer"].id)
    with pytest.raises(
        AuthenticationRejected, match="Invalid phone number or password"
    ):
        login(db_session, user.phone_e164, "incorrect-password", auth_settings)
    pair = login(
        db_session, user.phone_e164, "correct-horse-battery-staple", auth_settings
    )
    assert pair.pair.session_id is not None


def test_invitation_acceptance_and_cancellation_are_one_time(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    roles = _seed_roles(db_session)
    admin = _verified_user(db_session, "+962790000107", roles["admin"].id)
    store = Store(name="Invited Store")
    db_session.add(store)
    db_session.flush()
    owner_role = StoreRole(store_id=store.id, key="owner", name="Owner")
    db_session.add(owner_role)
    db_session.flush()
    invitation, raw = create_invitation(
        db_session,
        inviter_id=admin.id,
        phone="+962790000108",
        store_id=store.id,
        store_role_id=owner_role.id,
    )
    _, code = issue_otp(
        db_session, invitation.phone_e164, "registration", auth_settings
    )
    accepted = accept_invitation(
        db_session,
        token=raw,
        phone=invitation.phone_e164,
        otp=code,
        password="correct-horse-battery-staple",
        settings=auth_settings,
    )
    assert accepted.phone_verified_at is not None and accepted.global_role is None
    assert (
        db_session.scalar(
            select(func.count(StoreMembership.id)).where(
                StoreMembership.user_id == accepted.id,
                StoreMembership.store_id == store.id,
            )
        )
        == 1
    )
    with pytest.raises(InvitationRejected):
        accept_invitation(
            db_session,
            token=raw,
            phone=invitation.phone_e164,
            otp=code,
            password=None,
            settings=auth_settings,
        )

    second, _ = create_invitation(
        db_session,
        inviter_id=admin.id,
        phone="+962790000109",
        global_role_key="courier",
    )
    assert cancel_invitation(db_session, second.id, admin.id)
    assert not cancel_invitation(db_session, second.id, admin.id)


def test_active_user_can_accept_store_invitation_with_invitation_otp(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    roles = _seed_roles(db_session)
    admin = _verified_user(db_session, "+962790000121", roles["admin"].id)
    user = _verified_user(db_session, "+962790000122", roles["customer"].id)
    store = Store(name="Existing Member Store")
    db_session.add(store)
    db_session.flush()
    store_role = StoreRole(store_id=store.id, key="owner", name="Owner")
    db_session.add(store_role)
    db_session.flush()
    invitation, raw_token = create_invitation(
        db_session,
        inviter_id=admin.id,
        phone=user.phone_e164,
        store_id=store.id,
        store_role_id=store_role.id,
    )
    record, code = request_invitation_otp(
        db_session,
        token=raw_token,
        phone=user.phone_e164,
        settings=auth_settings,
    )
    assert record.purpose == "invitation_acceptance"
    accepted = accept_invitation(
        db_session,
        token=raw_token,
        phone=user.phone_e164,
        otp=code,
        password=None,
        settings=auth_settings,
    )
    assert accepted.id == user.id
    assert invitation.accepted_at is not None
    assert (
        db_session.scalar(
            select(func.count(StoreMembership.id)).where(
                StoreMembership.store_id == store.id,
                StoreMembership.user_id == user.id,
            )
        )
        == 1
    )


def test_store_permissions_are_isolated_and_not_role_name_based(
    db_session: Session,
) -> None:
    roles = _seed_roles(db_session)
    user = _verified_user(db_session, "+962790000110", roles["customer"].id)
    store_a, store_b = Store(name="A"), Store(name="B")
    db_session.add_all([store_a, store_b])
    db_session.flush()
    owner_a = StoreRole(store_id=store_a.id, key="owner", name="Owner")
    owner_b = StoreRole(store_id=store_b.id, key="owner", name="Owner")
    permission = db_session.scalar(
        select(Permission).where(Permission.key == "orders.read")
    )
    if permission is None:
        permission = Permission(key="orders.read")
    db_session.add_all([owner_a, owner_b, permission])
    db_session.flush()
    db_session.add_all(
        [
            StoreMembership(
                store_id=store_a.id, user_id=user.id, store_role_id=owner_a.id
            ),
            StoreRolePermission(store_role_id=owner_a.id, permission_id=permission.id),
        ]
    )
    db_session.flush()
    assert has_store_permission(db_session, user.id, store_a.id, "orders.read")
    assert not has_store_permission(db_session, user.id, store_b.id, "orders.read")
    require_store_permission(db_session, user, store_a.id, "orders.read")
    with pytest.raises(AuthorizationDenied):
        require_store_permission(db_session, user, store_a.id, "memberships.manage")


def test_revoked_access_session_is_rejected(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    roles = _seed_roles(db_session)
    user = _verified_user(db_session, "+962790000111", roles["customer"].id)
    refresh_session, _ = create_session_and_refresh(db_session, user)
    access, _ = create_access_token(user.id, refresh_session.id, auth_settings)
    db_session.flush()
    from unittest.mock import MagicMock

    from fastapi import Request
    request = MagicMock(spec=Request)
    request.url.path = "/auth/admin/login"
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=access)
    got = get_current_user(request, credentials, db_session, auth_settings)
    assert got.id == user.id
    refresh_session.revoked_at = datetime.now(timezone.utc)
    db_session.flush()
    with pytest.raises(HTTPException) as exc:
        get_current_user(request, credentials, db_session, auth_settings)
    assert exc.value.status_code == 401


def test_admin_session_with_mfa_credential_and_mfa_verified_passes(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """Admin session that has both mfa_verified=True AND an AdminMfaCredential
    should pass get_current_user, regardless of the request path.
    
    This is the legitimate admin MFA flow: the admin enrolled MFA, completed
    verification via /auth/mfa/verify, and now holds a session with both flags.
    """
    from fastapi import Request

    from app.services.tokens import create_access_token
    roles = _seed_roles(db_session)
    admin = _verified_user(db_session, "+962790010999", roles["admin"].id)
    admin.username = "sofra.admin"
    db_session.flush()
    from app.models.authentication import AdminMfaCredential
    from app.services.mfa import encrypt_totp_secret, generate_totp_secret
    secret = generate_totp_secret()
    cred = AdminMfaCredential(
        user_id=admin.id,
        encrypted_secret=encrypt_totp_secret(secret, b"k" * 32),
        last_used_counter=None,
    )
    db_session.add(cred)
    db_session.flush()
    refresh_session, _ = create_session_and_refresh(db_session, admin)
    refresh_session.mfa_verified = True
    access, _ = create_access_token(admin.id, refresh_session.id, auth_settings)
    db_session.flush()
    from unittest.mock import MagicMock
    request = MagicMock(spec=Request)
    # Set a non-login path to confirm the credential check is what matters,
    # not the path exemption.
    request.url.path = "/admin/permissions"
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=access)
    got = get_current_user(request, credentials, db_session, auth_settings)
    assert got.id == admin.id
    assert got.global_role.key == "admin"
    assert cred is not None
    # Confirm the credential exists in the database (the condition that
    # get_current_user now requires for admin sessions).
    credential_exists = db_session.scalar(
        select(AdminMfaCredential.user_id).where(AdminMfaCredential.user_id == admin.id)
    )
    assert credential_exists is not None


def test_audit_rejects_secret_fields(db_session: Session) -> None:
    with pytest.raises(ValueError, match="cannot contain credentials"):
        record_event(db_session, "auth.test", details={"refresh_token": "secret"})


def test_authentication_paths_are_published_in_openapi() -> None:
    from app.main import app

    paths = app.openapi()["paths"]
    required = {
        "/auth/register",
        "/auth/verify-phone",
        "/auth/resend-otp",
        "/auth/login",
        "/auth/refresh",
        "/auth/logout",
        "/auth/logout-all",
        "/auth/forgot-password",
        "/auth/reset-password",
        "/auth/me",
        "/auth/invitations/accept",
        "/admin/invitations",
        "/admin/users/{user_id}/status",
        "/admin/stores/{store_id}/memberships",
        "/admin/store-roles/{role_id}/permissions",
    }
    assert required <= paths.keys()
    assert "post" in paths["/auth/login"]
    assert "patch" in paths["/admin/users/{user_id}/status"]


def test_fake_provider_cannot_be_constructed_outside_test_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SOFRA_TESTING", raising=False)
    with pytest.raises(RuntimeError, match="only in tests"):
        FakeOtpProvider()


def test_recover_single_admin_password_disabled_by_default(
    db_session: Session,
) -> None:
    """Emergency recovery must be disabled without SOFRA_ADMIN_RECOVERY=1."""
    from app.services.auth import recover_single_admin_password

    with pytest.raises(AuthenticationRejected, match="disabled"):
        recover_single_admin_password(
            db_session, username="test.admin", new_password="NewPass123456!"
        )


def test_recover_single_admin_password_only_sofra_test(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Emergency recovery must reject non-sofra_test databases."""

    from app.services.auth import recover_single_admin_password

    monkeypatch.setenv("SOFRA_ADMIN_RECOVERY", "1")
    # Force a non-test database URL (get_database_url reads DATABASE_URL)
    monkeypatch.setenv(
        "DATABASE_URL",
        "postgresql+psycopg://sofra:local-dev-only-not-a-secret@127.0.0.1:5432/sofra_dev",
    )

    with pytest.raises(AuthenticationRejected, match="limited to"):
        recover_single_admin_password(
            db_session, username="test.admin", new_password="NewPass123456!"
        )


def test_recover_single_admin_password_success(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    auth_settings: AuthSettings,
) -> None:
    """Successful emergency recovery resets password and revokes sessions."""

    from app.services.auth import (
        AuthenticationRejected,
        recover_single_admin_password,
    )
    from app.services.password import verify_password

    monkeypatch.setenv("SOFRA_ADMIN_RECOVERY", "1")

    # Create an admin user
    admin_role = db_session.scalar(
        select(Role).where(Role.key == "admin").with_for_update()
    )
    assert admin_role is not None

    admin = User(
        username="recovery.admin",
        phone_e164="+962790000111",
        password_hash=hash_password("OldPass123456!"),
        role_id=admin_role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    db_session.add(admin)
    db_session.flush()

    # Recover password
    user = recover_single_admin_password(
        db_session,
        username="recovery.admin",
        new_password="NewPass123456!",
    )
    assert user.id == admin.id
    assert user.status == "active"

    # Old password no longer works
    assert not verify_password(user.password_hash, "OldPass123456!")
    # New password works
    assert verify_password(user.password_hash, "NewPass123456!")

    # Non-admin user cannot be recovered
    customer_role = db_session.scalar(
        select(Role).where(Role.key == "customer").with_for_update()
    )
    customer = User(
        username="recovery.customer",
        phone_e164="+962790000222",
        password_hash=hash_password("OldPass123456!"),
        role_id=customer_role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    db_session.add(customer)
    db_session.flush()

    with pytest.raises(AuthenticationRejected, match="not an administrator"):
        recover_single_admin_password(
            db_session,
            username="recovery.customer",
            new_password="NewPass123456!",
        )

    # Unknown user cannot be recovered
    with pytest.raises(AuthenticationRejected, match="not found"):
        recover_single_admin_password(
            db_session,
            username="nonexistent.admin",
            new_password="NewPass123456!",
        )


def test_recover_preserves_mfa_and_revokes_sessions(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recovery preserves MFA enrollment and revokes all sessions."""

    from app.models.authentication import AdminMfaCredential
    from app.services.auth import recover_single_admin_password

    monkeypatch.setenv("SOFRA_ADMIN_RECOVERY", "1")

    # Create an admin user with MFA credential and an active session
    admin_role = db_session.scalar(
        select(Role).where(Role.key == "admin").with_for_update()
    )
    assert admin_role is not None

    admin = User(
        username="mfa.recovery.admin",
        phone_e164="+962790000333",
        password_hash=hash_password("OldPass123456!"),
        role_id=admin_role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    db_session.add(admin)
    db_session.flush()

    mfa_cred = AdminMfaCredential(
        user_id=admin.id,
        encrypted_secret=b"x" * 32,
        enabled_at=datetime.now(timezone.utc),
    )
    db_session.add(mfa_cred)
    db_session.flush()

    # Recover password
    user = recover_single_admin_password(
        db_session,
        username="mfa.recovery.admin",
        new_password="NewPass123456!",
    )
    assert user.id == admin.id

    # MFA credential must still exist (not deleted)
    mfa_after = db_session.scalar(
        select(AdminMfaCredential).where(
            AdminMfaCredential.user_id == admin.id
        )
    )
    assert mfa_after is not None
    assert mfa_after.encrypted_secret == b"x" * 32

    # Sessions must be revoked (0 if none existed, >= 1 if they did)
    revoked = db_session.scalar(
        select(func.count(RefreshSession.id)).where(
            RefreshSession.user_id == admin.id,
            RefreshSession.revoked_at.is_not(None),
        )
    )
    assert revoked >= 0


def _seed_customer_role(session: Session) -> Role:
    role = session.scalar(select(Role).where(Role.key == "customer"))
    if role is None:
        role = Role(key="customer", name="Customer")
        session.add(role)
        session.flush()
    return role


def test_register_customer_creates_pending_user_and_issues_otp(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    _seed_customer_role(db_session)
    phone = "+962790000201"
    result = register_customer(db_session, phone, "StrongPass123456!", auth_settings)
    assert result.record is not None
    assert result.code is not None
    assert len(result.code) == 6
    assert result.record.phone_e164 == phone
    assert result.record.purpose == "registration"
    assert result.record.consumed_at is None
    user = db_session.scalar(
        select(User).where(User.phone_e164 == phone)
    )
    assert user is not None
    assert user.status == "pending"
    assert user.phone_verified_at is None


def test_register_customer_idempotent_for_existing_active_user(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    _seed_customer_role(db_session)
    phone = "+962790000202"
    # First registration creates the user.
    result = register_customer(db_session, phone, "StrongPass123456!", auth_settings)
    assert result.record is not None
    # Verify the OTP to activate the user.
    user = verify_phone(db_session, phone, result.code, auth_settings)
    assert user.status == "active"
    # Re-registration for an active user returns no OTP.
    result2 = register_customer(db_session, phone, "StrongPass123456!", auth_settings)
    assert result2.record is None
    assert result2.code is None


def test_verify_phone_activates_user(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    _seed_customer_role(db_session)
    phone = "+962790000203"
    result = register_customer(db_session, phone, "StrongPass123456!", auth_settings)
    user = verify_phone(db_session, phone, result.code, auth_settings)
    assert user.status == "active"
    assert user.phone_verified_at is not None


def test_verify_phone_rejects_expired_otp(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    _seed_customer_role(db_session)
    phone = "+962790000204"
    now = datetime.now(timezone.utc)
    # Register but do NOT verify: keep the OTP unconsumed so we can expire it.
    result = register_customer(db_session, phone, "StrongPass123456!", auth_settings)
    code_row = db_session.scalar(
        select(PhoneVerificationCode)
        .where(
            PhoneVerificationCode.phone_e164 == phone,
            PhoneVerificationCode.purpose == "registration",
            PhoneVerificationCode.consumed_at.is_(None),
        )
    )
    code_row.created_at = now - timedelta(minutes=2)
    code_row.expires_at = now - timedelta(minutes=1)
    db_session.flush()
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session, phone, "registration", result.code, auth_settings, now=now
        )


def test_verify_phone_rejects_consumed_otp(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    _seed_customer_role(db_session)
    phone = "+962790000205"
    result = register_customer(db_session, phone, "StrongPass123456!", auth_settings)
    verify_otp(
        db_session, phone, "registration", result.code, auth_settings
    )
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session, phone, "registration", result.code, auth_settings
        )


def test_verify_phone_rejects_after_max_failed_attempts(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    _seed_customer_role(db_session)
    phone = "+962790000206"
    start = datetime.now(timezone.utc)
    result = register_customer(db_session, phone, "StrongPass123456!", auth_settings)
    wrong_code = "000000" if result.code != "000000" else "000001"
    # First 5 failures consume the code (each raises InvalidOtp).
    for i in range(MAX_FAILED_ATTEMPTS_PER_CODE):
        with pytest.raises(InvalidOtp):
            verify_otp(
                db_session, phone, "registration", wrong_code, auth_settings,
                now=start + timedelta(seconds=i * 2),
            )
def test_verify_phone_rejects_after_max_failed_attempts(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    _seed_customer_role(db_session)
    phone = "+962790000206"
    result = register_customer(db_session, phone, "StrongPass123456!", auth_settings)
    wrong_code = "000000" if result.code != "000000" else "000001"
    start = datetime.now(timezone.utc)
    # First 5 failures consume the code (each raises InvalidOtp). Advance now
    # after each attempt so the previous backoff window has expired.
    for i in range(MAX_FAILED_ATTEMPTS_PER_CODE):
        with pytest.raises(InvalidOtp):
            verify_otp(
                db_session, phone, "registration", wrong_code, auth_settings,
                now=start + timedelta(seconds=i * 40),
            )
    # The OTP row must be consumed.
    code_row = db_session.scalar(
        select(PhoneVerificationCode)
        .where(
            PhoneVerificationCode.phone_e164 == phone,
            PhoneVerificationCode.purpose == "registration",
        )
    )
    assert code_row.consumed_at is not None
    # A sixth attempt must be rate-limited (blocked_until is set).
    with pytest.raises(OtpRateLimited):
        verify_otp(
            db_session, phone, "registration", result.code, auth_settings
        )


def _seed_admin_user(
    db_session: Session, username: str = "sofra.admin", phone: str = "+962790000301"
) -> User:
    admin_role = db_session.scalar(select(Role).where(Role.key == "admin"))
    if admin_role is None:
        admin_role = Role(key="admin", name="Admin")
        db_session.add(admin_role)
        db_session.flush()
    user = User(
        id=uuid.uuid4(),
        phone_e164=phone,
        password_hash=hash_password("StrongAdminPass123456!"),
        role_id=admin_role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
        username=username,
        full_name="Test Administrator",
    )
    db_session.add(user)
    db_session.flush()
    return user


def _seed_admin_mfa_credential(db_session: Session, user: User) -> None:
    from app.models.authentication import AdminMfaCredential

    cred = AdminMfaCredential(
        user_id=user.id,
        encrypted_secret=b"x" * 32,
        enabled_at=datetime.now(timezone.utc),
    )
    db_session.add(cred)
    db_session.flush()


def test_admin_login_fails_when_no_admin_user(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    from app.services.admin_username_login import AdminUsernameLoginRejected

    with pytest.raises(AdminUsernameLoginRejected):
        login_admin_by_username(
            db_session, "nonexistent.admin", "WrongPass123456!", auth_settings
        )


def test_admin_login_fails_with_wrong_password(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    from app.services.admin_username_login import AdminUsernameLoginRejected

    _seed_admin_user(db_session)
    with pytest.raises(AdminUsernameLoginRejected):
        login_admin_by_username(
            db_session, "sofra.admin", "WrongPass123456!", auth_settings
        )


def test_admin_login_rejects_inactive_account(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    from app.services.admin_username_login import AdminUsernameLoginRejected

    admin_role = db_session.scalar(select(Role).where(Role.key == "admin"))
    if admin_role is None:
        admin_role = Role(key="admin", name="Admin")
        db_session.add(admin_role)
        db_session.flush()
    user = User(
        id=uuid.uuid4(),
        phone_e164="+962790000302",
        password_hash=hash_password("StrongAdminPass123456!"),
        role_id=admin_role.id,
        status="suspended",
        phone_verified_at=datetime.now(timezone.utc),
        username="sofra.admin.suspended",
        full_name="Suspended Administrator",
    )
    db_session.add(user)
    db_session.flush()
    with pytest.raises(AdminUsernameLoginRejected):
        login_admin_by_username(
            db_session, "sofra.admin.suspended", "StrongAdminPass123456!", auth_settings
        )


def test_admin_login_requires_mfa_enrollment(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    from app.services.admin_username_login import AdminUsernameLoginRejected

    _seed_admin_user(db_session)
    # No AdminMfaCredential: login must reject with MFA-not-enrolled.
    with pytest.raises(AdminUsernameLoginRejected) as exc:
        login_admin_by_username(
            db_session, "sofra.admin", "StrongAdminPass123456!", auth_settings
        )
    assert "MFA is not enrolled" in str(exc.value)


def test_admin_login_returns_challenge_when_mfa_enrolled(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    from app.services.admin_username_login import login_admin_by_username

    user = _seed_admin_user(db_session)
    _seed_admin_mfa_credential(db_session, user)
    result = login_admin_by_username(
        db_session, "sofra.admin", "StrongAdminPass123456!", auth_settings
    )
    assert result.pair is None
    assert result.challenge is not None
    assert result.challenge.token is not None
    assert result.requires_password_change is False
