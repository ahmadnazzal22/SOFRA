from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timezone
from typing import cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.deps import get_auth_settings, get_db
from app.api.routes.auth import get_otp_dispatcher
from app.core.auth_settings import AuthSettings
from app.main import app
from app.models.identity import Role, User
from app.models.stores import Store, StoreRole
from app.services.auth import recover_single_admin_password
from app.services.mfa import totp_code
from app.services.otp import FakeOtpProvider, OtpDispatcher
from app.services.password import hash_password

SECRET = "j" * 32
OTP_SECRET = "o" * 32
MFA_KEY = b"m" * 32
ADMIN_PASSWORD = "Abcdef12345678"
STAFF_PASSWORD = "Abcdef12345678"


@pytest.fixture
def auth_settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=SECRET.encode(),
        jwt_algorithm="HS256",
        jwt_issuer="sofra-e2e",
        jwt_audience="sofra-e2e-api",
        otp_hmac_secret=OTP_SECRET.encode(),
        mfa_encryption_key=MFA_KEY,
    )


@pytest.fixture
def client(
    test_engine: Engine, auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> Generator[tuple[TestClient, Session, FakeOtpProvider], None, None]:
    monkeypatch.setenv("AUTH_JWT_SIGNING_SECRET", SECRET)
    monkeypatch.setenv("AUTH_OTP_HMAC_SECRET", OTP_SECRET)
    monkeypatch.setenv("SOFRA_TESTING", "1")
    monkeypatch.setenv("SOFRA_EMERGENCY_ADMIN_RECOVERY", "1")
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    fake = FakeOtpProvider()
    dispatcher = OtpDispatcher(fake, FakeOtpProvider())

    def _get_db() -> Generator[Session, None, None]:
        yield session

    def _get_dispatcher() -> OtpDispatcher:
        return dispatcher

    def _get_settings() -> AuthSettings:
        return auth_settings

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_otp_dispatcher] = _get_dispatcher
    app.dependency_overrides[get_auth_settings] = _get_settings
    try:
        yield TestClient(app), session, fake
    finally:
        app.dependency_overrides.clear()
        transaction.rollback()
        connection.close()


def _admin_role_id(session: Session) -> uuid.UUID:
    role = session.scalar(select(Role).where(Role.key == "admin"))
    assert role is not None
    return role.id


def _create_admin_user(session: Session, username: str = "e2e.admin") -> User:
    admin_role_id = _admin_role_id(session)
    password_hash = hash_password(ADMIN_PASSWORD)
    user = User(
        username=username,
        email=f"{username}@example.test",
        password_hash=password_hash,
        role_id=admin_role_id,
        status="active",
        full_name="E2E Administrator",
        phone_e164="+962790000001",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _json(resp) -> dict:
    return cast(dict, resp.json())


def _staff_login(
    test_client: TestClient,
    username: str,
    password: str,
    *,
    phone: str | None = None,
) -> str | None:
    """Log in a staff account.

    Couriers use username+password on ``/auth/courier/login``; phone-verified
    staff/restaurant accounts use phone+password on ``/auth/login``.
    """
    if phone is not None:
        resp = test_client.post(
            "/auth/login",
            json={"phone": phone, "password": password},
        )
    else:
        resp = test_client.post(
            "/auth/courier/login",
            json={"username": username, "password": password},
        )
    if resp.status_code != 200:
        return None
    body = _json(resp)
    # TokenResponse has access_token/refresh_token; a challenge has requires_mfa.
    if body.get("requires_mfa"):
        return None
    return body.get("access_token")


def _admin_credentials(
    test_client: TestClient, session: Session, username: str, password: str,
    settings: AuthSettings,
) -> str | None:
    """Return an admin access token, enrolling MFA on first use."""
    admin = session.scalar(select(User).where(User.username == username))
    if admin is None:
        return None
    secret = _enroll_admin_mfa(session, admin, settings)
    resp = test_client.post(
        "/auth/admin/login",
        json={"username": username, "password": password},
    )
    if resp.status_code != 200:
        return None
    body = _json(resp)
    if not body.get("requires_mfa"):
        return body.get("access_token")
    resp = test_client.post(
        "/auth/mfa/verify",
        json={"challenge_token": body["challenge_token"], "code": totp_code(secret)},
    )
    if resp.status_code != 200:
        return None
    return _json(resp)["access_token"]


def _store_ids(session: Session) -> tuple[uuid.UUID, uuid.UUID]:
    store = session.scalar(select(Store).where(Store.is_active.is_(True)).limit(1))
    assert store is not None
    role = session.scalar(
        select(StoreRole).where(
            StoreRole.store_id == store.id,
            StoreRole.key == "owner",
            StoreRole.is_active.is_(True),
        ).limit(1)
    )
    assert role is not None
    return store.id, role.id


def test_admin_user_creation_requires_authentication(
    client: tuple[TestClient, Session, FakeOtpProvider],
) -> None:
    test_client, _session, _fake = client
    # /admin/users is the current provisioning endpoint; it must refuse
    # unauthenticated creation rather than silently bootstrapping an admin.
    resp = test_client.post(
        "/admin/users",
        json={
            "username": "sneaky.admin",
            "email": "sneaky@example.test",
            "password": ADMIN_PASSWORD,
            "role_key": "admin",
        },
    )
    assert resp.status_code == 401, resp.text


def test_admin_user_creation_rejects_duplicate_email(
    client: tuple[TestClient, Session, FakeOtpProvider],
    auth_settings: AuthSettings,
) -> None:
    test_client, session, _fake = client
    _create_admin_user(session)
    admin_token = _admin_credentials(
        test_client, session, "e2e.admin", ADMIN_PASSWORD, auth_settings
    )
    assert admin_token is not None

    resp = test_client.post(
        "/admin/users",
        json={
            "username": "dup.admin",
            "email": "e2e.admin@example.test",
            "phone": "+962790000099",
            "full_name": "Dup Admin",
            "password": ADMIN_PASSWORD,
            "global_role_key": "admin",
        },
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 409, resp.text


def test_staff_login_by_username_and_password(
    client: tuple[TestClient, Session, FakeOtpProvider],
    auth_settings: AuthSettings,
) -> None:
    test_client, session, _fake = client
    _create_admin_user(session)
    token = _admin_credentials(
        test_client, session, "e2e.admin", ADMIN_PASSWORD, auth_settings
    )
    assert token is not None

    # Phone path must not accept a staff username (no method mixing between roles).
    resp = test_client.post(
        "/auth/login",
        json={"phone": "e2e.admin", "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 401


def test_admin_creates_courier_who_can_login(
    client: tuple[TestClient, Session, FakeOtpProvider],
    auth_settings: AuthSettings,
) -> None:
    test_client, session, _fake = client
    _create_admin_user(session)
    admin_token = _admin_credentials(
        test_client, session, "e2e.admin", ADMIN_PASSWORD, auth_settings
    )
    assert admin_token is not None

    resp = test_client.post(
        "/admin/users",
        json={
            "username": "e2e.courier",
            "email": "courier@example.test",
            "phone": "+962790000002",
            "password": STAFF_PASSWORD,
            "full_name": "E2E Courier",
            "global_role_key": "courier",
        },
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 201, resp.text
    created = _json(resp)
    assert created["username"] == "e2e.courier"
    assert created["global_role"] == "courier"
    assert created["status"] == "active"
    assert "password" not in created

    # Logout admin, then the created courier logs in with the assigned name+password.
    test_client.post("/auth/logout", headers={"Authorization": f"Bearer {admin_token}"})
    courier_resp = test_client.post(
        "/auth/courier/login",
        json={"username": "e2e.courier", "password": STAFF_PASSWORD},
    )
    assert courier_resp.status_code == 200, courier_resp.text
    courier_token = _json(courier_resp)["access_token"]
    assert courier_token

    # Courier cannot use the phone login path.
    resp = test_client.post(
        "/auth/login",
        json={"phone": "e2e.courier", "password": STAFF_PASSWORD},
    )
    assert resp.status_code == 401


def test_admin_creates_restaurant_who_can_login(
    client: tuple[TestClient, Session, FakeOtpProvider],
    auth_settings: AuthSettings,
) -> None:
    test_client, session, _fake = client
    _create_admin_user(session)
    admin_token = _admin_credentials(
        test_client, session, "e2e.admin", ADMIN_PASSWORD, auth_settings
    )
    assert admin_token is not None

    store_id, owner_role_id = _store_ids(session)
    resp = test_client.post(
        "/admin/users",
        json={
            "username": "e2e.restaurant",
            "email": "restaurant@example.test",
            "phone": "+962790000003",
            "password": STAFF_PASSWORD,
            "full_name": "E2E Restaurant",
            "global_role_key": "staff",
            "store_id": str(store_id),
            "store_role_id": str(owner_role_id),
        },
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 201, resp.text
    created = _json(resp)
    assert created["username"] == "e2e.restaurant"
    assert created["global_role"] == "staff"
    assert "password" not in created

    test_client.post("/auth/logout", headers={"Authorization": f"Bearer {admin_token}"})
    restaurant_token = _staff_login(
        test_client, "e2e.restaurant", STAFF_PASSWORD, phone="+962790000003"
    )
    assert restaurant_token is not None


def _enroll_admin_mfa(session: Session, user: User, settings: AuthSettings) -> str:
    """Enroll TOTP for an admin by writing a real encrypted credential.

    Returns the plaintext secret so the test can generate a valid code.
    """
    from app.models.authentication import AdminMfaCredential
    from app.services.mfa import encrypt_totp_secret, generate_totp_secret

    assert settings.mfa_encryption_key is not None
    secret = generate_totp_secret()
    session.add(
        AdminMfaCredential(
            user_id=user.id,
            encrypted_secret=encrypt_totp_secret(secret, settings.mfa_encryption_key),
        )
    )
    session.flush()
    return secret


def test_admin_mfa_is_enforced_and_not_bypassed(
    client: tuple[TestClient, Session, FakeOtpProvider],
    auth_settings: AuthSettings,
) -> None:
    test_client, session, _fake = client
    admin = _create_admin_user(session)
    secret = _enroll_admin_mfa(session, admin, auth_settings)

    resp = test_client.post(
        "/auth/admin/login",
        json={"username": "e2e.admin", "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    body = _json(resp)
    assert body["requires_mfa"] is True
    challenge_token = body["challenge_token"]
    assert challenge_token is not None

    # A wrong TOTP is rejected and does not mint a session.
    resp = test_client.post(
        "/auth/mfa/verify",
        json={"challenge_token": challenge_token, "code": "000000"},
    )
    assert resp.status_code == 401, resp.text

    # A fresh challenge verifies with a valid TOTP code.
    resp = test_client.post(
        "/auth/admin/login",
        json={"username": "e2e.admin", "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    body = _json(resp)
    assert body["requires_mfa"] is True
    resp = test_client.post(
        "/auth/mfa/verify",
        json={"challenge_token": body["challenge_token"], "code": totp_code(secret)},
    )
    assert resp.status_code == 200, resp.text
    verified = _json(resp)
    assert verified["access_token"] and verified["refresh_token"]


def test_customer_phone_login_with_otp(
    client: tuple[TestClient, Session, FakeOtpProvider],
) -> None:
    test_client, session, _fake = client
    phone = "+9627900004321"
    resp = test_client.post(
        "/auth/register",
        json={"phone": phone, "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 202, resp.text
    assert len(_fake.deliveries) == 1
    assert _fake.deliveries[0][0] == phone
    code = _fake.deliveries[0][1]

    user = session.scalar(select(User).where(User.phone_e164 == phone))
    assert user is not None

    resp = test_client.post(
        "/auth/verify-phone",
        json={"phone": phone, "code": code},
    )
    assert resp.status_code == 200, resp.text
    assert _json(resp)["status"] == "active"

    resp = test_client.post(
        "/auth/login",
        json={"phone": phone, "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    body = _json(resp)
    assert body["access_token"] and body["refresh_token"]
    assert "password" not in body

    # Customer has no username; staff username path must reject the phone.
    resp = test_client.post(
        "/auth/admin/login",
        json={"username": phone, "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 401


def test_emergency_admin_password_recovery_then_login_mfa_and_admin_access(
    client: tuple[TestClient, Session, FakeOtpProvider],
    auth_settings: AuthSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    test_client, session, _fake = client
    # 1. Create an admin, then recover its password via the CLI-only service
    #    (no HTTP endpoint) to prove emergency recovery works end to end.
    admin = _create_admin_user(session, username="test.admin")
    admin.password_hash = hash_password("OriginalAdminPass1!")
    session.flush()

    recovery_password = "RecoveredAdminPass12345!"
    monkeypatch.setenv("SOFRA_ADMIN_RECOVERY", "1")
    recovered = recover_single_admin_password(
        session, username="test.admin", new_password=recovery_password
    )
    assert recovered.username == "test.admin"
    assert recovered.status == "active"

    # 2. Enroll MFA so the next login must challenge.
    secret = _enroll_admin_mfa(session, recovered, auth_settings)

    # 3. Login with the recovered password (staff path, no phone) -> challenge.
    resp = test_client.post(
        "/auth/admin/login",
        json={"username": "test.admin", "password": recovery_password},
    )
    assert resp.status_code == 200, resp.text
    body = _json(resp)
    assert body["requires_mfa"] is True
    challenge_token = body["challenge_token"]
    assert challenge_token is not None

    # 4. Verify the MFA challenge with a valid TOTP code.
    resp = test_client.post(
        "/auth/mfa/verify",
        json={"challenge_token": challenge_token, "code": totp_code(secret)},
    )
    assert resp.status_code == 200, resp.text
    verified = _json(resp)
    assert verified["access_token"] and verified["refresh_token"]
    access_token = verified["access_token"]

    # 5. Access /admin/permissions with the recovered admin token.
    resp = test_client.get(
        "/admin/permissions",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert resp.status_code == 200, resp.text

    # 6. Password must not appear in any response body.
    assert "password" not in body
    assert "password_hash" not in body
