"""End-to-end verification of admin-created courier username login on sofra_test.

Covers the requirement flow:
1. A courier account is created with username + password (as the admin API does).
2. Courier logs in via POST /auth/courier/login with the same credentials.
3. Wrong password / unknown user / suspended account are rejected with generic 401.
4. Non-courier roles cannot use the courier login path.
5. No password or token is echoed in error bodies or audit details.

The account is inserted directly at the service layer (mirroring what
POST /admin/users does: Argon2id password hash, role=courier, status=active,
CourierProfile linked to the user). The login itself goes through the real
FastAPI TestClient against the disposable sofra_test cluster.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_auth_settings, get_client_ip, get_db
from app.api.routes.auth import get_otp_dispatcher
from app.core.auth_settings import AuthSettings
from app.main import app
from app.models.authentication import AuthAuditLog
from app.models.courier import CourierProfile
from app.models.identity import Role, User
from app.services.otp import FakeOtpProvider, OtpDispatcher
from app.services.password import hash_password
from tests.test_http_auth import HttpAuthEnvironment, _auth

COURIER_USERNAME = "sofra.test.courier"
COURIER_PHONE = "+962790000999"
COURIER_PASSWORD = "CorrectHorseBatteryStaple12"
WRONG_PASSWORD = "WrongPassword1234567"


@pytest.fixture
def auth_settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"o" * 32,
        mfa_encryption_key=b"m" * 32,
        google_client_id="sofra-test-client.apps.googleusercontent.com",
    )


@pytest.fixture
def env_client(
    test_engine, auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    connection = test_engine.connect()
    transaction = connection.begin()

    def session_factory() -> Session:
        return Session(bind=connection, join_transaction_mode="create_savepoint")

    env = HttpAuthEnvironment(session_factory, auth_settings)
    env.ensure_roles("customer", "courier", "admin")

    def override_get_db():
        db = session_factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def override_settings():
        return auth_settings

    def override_dispatcher():
        return OtpDispatcher(env.whatsapp, FakeOtpProvider())

    def override_client_ip():
        return "198.51.100.43"

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_auth_settings] = override_settings
    app.dependency_overrides[get_otp_dispatcher] = override_dispatcher
    app.dependency_overrides[get_client_ip] = override_client_ip
    try:
        yield env, TestClient(app)
    finally:
        app.dependency_overrides.clear()
        transaction.rollback()
        connection.close()


def _create_courier_account(env, username: str, phone: str, password: str, status: str = "active") -> uuid.UUID:
    """Mirror admin user creation: Argon2id hash, courier role, active, profile."""
    with env.session() as db:
        role = db.scalar(select(Role).where(Role.key == "courier"))
        assert role is not None, "courier role must be seeded"
        user = User(
            phone_e164=phone,
            password_hash=hash_password(password),
            role_id=role.id,
            status=status,
            phone_verified_at=datetime.now(timezone.utc) if status == "active" else None,
            username=username,
            full_name="مندوب اختبار",
        )
        db.add(user)
        db.flush()
        db.add(CourierProfile(user_id=user.id, availability="offline", wallet_blocked=False))
        db.commit()
        db.refresh(user)
        return user.id


def test_admin_created_courier_can_login_via_username(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    courier_id = _create_courier_account(env, COURIER_USERNAME, COURIER_PHONE, COURIER_PASSWORD)

    with env.session() as db:
        profile = db.scalar(
            select(CourierProfile).where(CourierProfile.user_id == courier_id)
        )
        assert profile is not None
        assert profile.availability == "offline"
        assert profile.wallet_blocked is False

    login = client.post(
        "/auth/courier/login",
        json={"username": COURIER_USERNAME, "password": COURIER_PASSWORD},
    )
    assert login.status_code == 200, login.text
    body = login.json()
    assert set(body) == {
        "access_token",
        "token_type",
        "expires_in",
        "refresh_token",
        "session_id",
        "requires_password_change",
    }
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == 120
    assert body["access_token"] and body["refresh_token"]
    assert body["requires_password_change"] is False

    me = client.get("/auth/me", headers=_auth(body["access_token"]))
    assert me.status_code == 200, me.text
    assert me.json()["global_role"] == "courier"
    assert me.json()["username"] == COURIER_USERNAME


def test_wrong_password_is_generic_401_without_credential_echo(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    _create_courier_account(env, COURIER_USERNAME, COURIER_PHONE, COURIER_PASSWORD)

    wrong = client.post(
        "/auth/courier/login",
        json={"username": COURIER_USERNAME, "password": WRONG_PASSWORD},
    )
    assert wrong.status_code == 401, wrong.text
    assert wrong.json() == {"detail": "Invalid username or password."}
    body = str(wrong.json())
    assert COURIER_PASSWORD not in body
    assert WRONG_PASSWORD not in body
    assert "argon2" not in body
    assert "password_hash" not in body


def test_unknown_username_is_generic_401_no_enumeration(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    _create_courier_account(env, COURIER_USERNAME, COURIER_PHONE, COURIER_PASSWORD)

    unknown = client.post(
        "/auth/courier/login",
        json={"username": "no-such-courier", "password": COURIER_PASSWORD},
    )
    assert unknown.status_code == 401
    assert unknown.json() == {"detail": "Invalid username or password."}


def test_suspended_courier_cannot_login(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    _create_courier_account(env, COURIER_USERNAME, COURIER_PHONE, COURIER_PASSWORD, status="suspended")

    suspended = client.post(
        "/auth/courier/login",
        json={"username": COURIER_USERNAME, "password": COURIER_PASSWORD},
    )
    assert suspended.status_code == 401, suspended.text


def test_courier_login_path_rejects_customer_role(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    with env.session() as db:
        role = db.scalar(select(Role).where(Role.key == "customer"))
        assert role is not None
        customer = User(
            phone_e164="+962790000101",
            password_hash=hash_password(COURIER_PASSWORD),
            role_id=role.id,
            status="active",
            phone_verified_at=datetime.now(timezone.utc),
            username="sofra.test.customer",
            full_name="Test Customer",
        )
        db.add(customer)
        db.commit()

    response = client.post(
        "/auth/courier/login",
        json={"username": "sofra.test.customer", "password": COURIER_PASSWORD},
    )
    assert response.status_code == 401, response.text
    assert response.json() == {"detail": "Invalid username or password."}


def test_no_credentials_in_failed_login_audit(
    env_client: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = env_client
    _create_courier_account(env, COURIER_USERNAME, COURIER_PHONE, COURIER_PASSWORD)

    client.post(
        "/auth/courier/login",
        json={"username": COURIER_USERNAME, "password": WRONG_PASSWORD},
    )

    with env.session() as db:
        rows = db.scalars(
            select(AuthAuditLog).where(AuthAuditLog.event_type == "auth.courier_login.failed")
        ).all()
        for row in rows:
            details = str(row.details)
            assert COURIER_PASSWORD not in details
            assert WRONG_PASSWORD not in details
            assert "argon2" not in details
            assert "password_hash" not in details
