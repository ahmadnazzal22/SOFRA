from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from typing import cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.deps import get_db
from app.api.routes.auth import get_otp_dispatcher
from app.core.auth_settings import AuthSettings
from app.main import app
from app.models.identity import Role, User
from app.models.stores import Store, StoreRole
from app.services.auth import create_initial_admin, recover_single_admin_password
from app.services.mfa import activate_mfa
from app.services.otp import FakeOtpProvider, OtpDispatcher
from app.services.password import hash_password

SECRET = "j" * 32
OTP_SECRET = "o" * 32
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

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_otp_dispatcher] = _get_dispatcher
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
    )
    session.add(user)
    session.flush()
    return user


def _json(resp) -> dict:
    return cast(dict, resp.json())


def _staff_login(test_client: TestClient, username: str, password: str) -> str | None:
    resp = test_client.post(
        "/auth/staff/login",
        json={"username": username, "password": password},
    )
    if resp.status_code != 200:
        return None
    body = _json(resp)
    if body.get("kind") != "tokens":
        return None
    return body["access_token"]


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


def test_initial_admin_provisioning_is_one_time_guard(test_engine: Engine) -> None:
    # sofra_test already contains an administrator; initial provisioning is closed.
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        with pytest.raises(ValueError, match="Initial provisioning is closed"):
            create_initial_admin(
                session, "provision.admin", "admin@example.test", ADMIN_PASSWORD
            )
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def test_provisioning_endpoint_is_closed_when_admin_exists(
    client: tuple[TestClient, Session, FakeOtpProvider],
) -> None:
    test_client, _session, _fake = client
    _create_admin_user(_session)
    resp = test_client.post(
        "/auth/admin/provision",
        json={
            "username": "provision.admin2",
            "email": "provision2@example.test",
            "password": ADMIN_PASSWORD,
        },
    )
    assert resp.status_code == 409, resp.text


def test_staff_login_by_username_and_password(
    client: tuple[TestClient, Session, FakeOtpProvider],
) -> None:
    test_client, session, _fake = client
    _create_admin_user(session)
    resp = test_client.post(
        "/auth/staff/login",
        json={"username": "e2e.admin", "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    body = _json(resp)
    assert body["kind"] == "tokens"
    assert body["access_token"] and body["refresh_token"] and body["session_id"]
    assert "password" not in body and "password_hash" not in body

    # Phone path must not accept a staff username (no method mixing between roles).
    resp = test_client.post(
        "/auth/login",
        json={"phone": "e2e.admin", "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 401


def test_admin_creates_courier_who_can_login(
    client: tuple[TestClient, Session, FakeOtpProvider],
) -> None:
    test_client, session, _fake = client
    _create_admin_user(session)
    admin_token = _staff_login(test_client, "e2e.admin", ADMIN_PASSWORD)
    assert admin_token is not None

    resp = test_client.post(
        "/admin/users",
        json={
            "username": "e2e.courier",
            "email": "courier@example.test",
            "password": STAFF_PASSWORD,
            "role_key": "courier",
            "full_name": "E2E Courier",
        },
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 201, resp.text
    created = _json(resp)
    assert created["username"] == "e2e.courier"
    assert created["role_key"] == "courier"
    assert created["status"] == "active"
    assert "password" not in created

    # Logout admin, then the created courier logs in with the assigned name+password.
    test_client.post("/auth/logout", headers={"Authorization": f"Bearer {admin_token}"})
    courier_token = _staff_login(test_client, "e2e.courier", STAFF_PASSWORD)
    assert courier_token is not None

    # Courier cannot use the phone login path.
    resp = test_client.post(
        "/auth/login",
        json={"phone": "e2e.courier", "password": STAFF_PASSWORD},
    )
    assert resp.status_code == 401


def test_admin_creates_restaurant_who_can_login(
    client: tuple[TestClient, Session, FakeOtpProvider],
) -> None:
    test_client, session, _fake = client
    _create_admin_user(session)
    admin_token = _staff_login(test_client, "e2e.admin", ADMIN_PASSWORD)
    assert admin_token is not None

    store_id, owner_role_id = _store_ids(session)
    resp = test_client.post(
        "/admin/users",
        json={
            "username": "e2e.restaurant",
            "email": "restaurant@example.test",
            "password": STAFF_PASSWORD,
            "role_key": "staff",
            "store_id": str(store_id),
            "store_role_id": str(owner_role_id),
            "full_name": "E2E Restaurant",
        },
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert resp.status_code == 201, resp.text
    created = _json(resp)
    assert created["username"] == "e2e.restaurant"
    assert created["role_key"] == "staff"
    assert "password" not in created

    test_client.post("/auth/logout", headers={"Authorization": f"Bearer {admin_token}"})
    restaurant_token = _staff_login(test_client, "e2e.restaurant", STAFF_PASSWORD)
    assert restaurant_token is not None


def test_admin_mfa_is_enforced_and_not_bypassed(
    client: tuple[TestClient, Session, FakeOtpProvider],
) -> None:
    test_client, session, _fake = client
    admin = _create_admin_user(session)
    activate_mfa(session, user_id=admin.id, encrypted_secret=b"x" * 32)
    session.flush()

    resp = test_client.post(
        "/auth/staff/login",
        json={"username": "e2e.admin", "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    body = _json(resp)
    assert body["kind"] == "mfa_required"
    assert body["challenge_id"] is not None
    assert body["challenge_token"] is not None  # test-mode delivery seam

    # Wrong token is rejected; it also backoffs the challenge.
    resp = test_client.post(
        "/auth/staff/mfa-verify",
        json={"challenge_id": body["challenge_id"], "token": "wrong-token"},
    )
    assert resp.status_code == 400, resp.text

    # A fresh challenge verifies with the correct delivered token.
    resp = test_client.post(
        "/auth/staff/login",
        json={"username": "e2e.admin", "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 200, resp.text
    body = _json(resp)
    assert body["kind"] == "mfa_required"
    assert body["challenge_id"] is not None
    resp = test_client.post(
        "/auth/staff/mfa-verify",
        json={"challenge_id": body["challenge_id"], "token": body["challenge_token"]},
    )
    assert resp.status_code == 200, resp.text
    verified = _json(resp)
    assert verified["kind"] == "tokens"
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
        "/auth/staff/login",
        json={"username": phone, "password": ADMIN_PASSWORD},
    )
    assert resp.status_code == 401


def test_emergency_admin_password_recovery_then_login_mfa_and_admin_access(
    client: tuple[TestClient, Session, FakeOtpProvider],
) -> None:
    test_client, session, _fake = client

    # 1. Recover test.admin password via CLI-only service (no HTTP endpoint).
    recovery_password = "RecoveredAdminPass12345!"
    os.environ["SOFRA_ADMIN_RECOVERY"] = "1"
    user = recover_single_admin_password(
        session, username="test.admin", new_password=recovery_password
    )
    assert user.username == "test.admin"
    assert user.status == "active"

    # 2. Login with username + new password (staff path, no phone).
    resp = test_client.post(
        "/auth/staff/login",
        json={"username": "test.admin", "password": recovery_password},
    )
    assert resp.status_code == 200, resp.text
    body = _json(resp)
    assert body["kind"] == "mfa_required"  # test.admin has MFA enrolled
    assert body["challenge_id"] is not None
    assert body["challenge_token"] is not None  # test-mode delivery seam

    # 3. Verify MFA challenge.
    resp = test_client.post(
        "/auth/staff/mfa-verify",
        json={"challenge_id": body["challenge_id"], "token": body["challenge_token"]},
    )
    assert resp.status_code == 200, resp.text
    verified = _json(resp)
    assert verified["kind"] == "tokens"
    access_token = verified["access_token"]
    assert access_token

    # 4. Access /admin/permissions with the recovered admin token.
    resp = test_client.get(
        "/admin/permissions",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    assert resp.status_code == 200, resp.text

    # 5. Password must not appear in response body.
    assert "password" not in body
    assert "password_hash" not in body
