"""HTTP/ASGI tests for the authentication API on PostgreSQL (sofra_test).

These tests drive the real FastAPI application through the ASGI interface
(``fastapi.testclient.TestClient``). ``httpx`` is an approved **dev** dependency
(``[project.optional-dependencies].dev``), so the module runs rather than skips.

All requests run against sessions bound to the shared ``test_engine``
(``sofra_test`` only). Every test uses unique phone numbers and the fixture
deletes exactly the rows the tests created; no TRUNCATE or general cleanup.

``get_client_ip`` is overridden with a dedicated documentation IP per test
environment so the M2 login limiter is deterministic and its audit rows can be
cleaned up precisely.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import pytest

pytest.importorskip(
    "httpx",
    reason="M3 HTTP tests need httpx for the ASGI TestClient; "
    "installing it is a pending dependency approval.",
)

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.deps import get_auth_settings, get_client_ip, get_db
from app.api.routes.auth import get_otp_dispatcher
from app.core.auth_settings import AuthSettings
from app.main import app
from app.models.authentication import (
    AdminMfaCredential,
    AuthAuditLog,
    OtpDeliveryReceipt,
    PhoneVerificationCode,
    PhoneVerificationLimit,
)
from app.models.identity import Role, User
from app.services.login_rate_limit import (
    GENERIC_RATE_LIMIT_MESSAGE,
    PHONE_MAX_FAILURES,
    phone_audit_key,
)
from app.services.mfa import encrypt_totp_secret, generate_totp_secret, totp_code
from app.services.otp import (
    DisabledOtpProvider,
    FakeOtpProvider,
    OtpDeliveryError,
    OtpDispatcher,
)
from app.services.password import hash_password
from app.services.refresh_rate_limit import (
    INVALID_IP_LIMIT,
    REJECTED_EVENT,
    SESSION_ROTATION_LIMIT,
)

TEST_CLIENT_IP = "198.51.100.42"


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


@lru_cache(maxsize=1)
def _password_hash() -> str:
    return hash_password("correct-horse-battery-staple")


def _unique_phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


class HttpAuthEnvironment:
    """Runs the app against sofra_test inside one rolled-back transaction.

    ``auth_audit_logs`` is append-only, so this suite cannot clean up with
    DELETE. Instead every request runs on the same connection inside an outer
    transaction that the fixture rolls back, which also removes users, OTP rows,
    invitations and audit rows without touching any other test's data.
    """

    def __init__(self, session_factory, settings: AuthSettings) -> None:
        self._session_factory = session_factory
        self.settings = settings
        self.whatsapp = FakeOtpProvider()
        self.sms = FakeOtpProvider()
        self._phones: list[str] = []

    def session(self) -> Session:
        return self._session_factory()

    def ensure_roles(self, *keys: str) -> None:
        with self.session() as db:
            for key in keys:
                db.execute(
                    insert(Role)
                    .values(key=key, name=key.title())
                    .on_conflict_do_nothing(index_elements=["key"])
                )
            db.commit()

    def create_verified_user(
        self, phone: str | None = None, role_key: str = "customer"
    ) -> str:
        phone = phone or _unique_phone()
        with self.session() as db:
            role = db.scalar(select(Role).where(Role.key == role_key))
            assert role is not None, f"role {role_key} must be seeded first"
            db.add(
                User(
                    phone_e164=phone,
                    password_hash=_password_hash(),
                    role_id=role.id,
                    status="active",
                    phone_verified_at=datetime.now(timezone.utc),
                )
            )
            db.commit()
        self._phones.append(phone)
        return phone

    def enroll_admin_mfa(self, phone: str) -> str:
        secret = generate_totp_secret()
        encryption_key = self.settings.mfa_encryption_key
        assert encryption_key is not None
        with self.session() as db:
            user = db.scalar(select(User).where(User.phone_e164 == phone))
            assert user is not None
            db.add(
                AdminMfaCredential(
                    user_id=user.id,
                    encrypted_secret=encrypt_totp_secret(secret, encryption_key),
                )
            )
            db.commit()
        return secret

    def seed_login_failures(self, count: int, *, phone: str) -> None:
        """Write ``count`` login-failure audit rows inside the test transaction."""
        phone_key = phone_audit_key(phone, self.settings)
        now = datetime.now(timezone.utc)
        with self.session() as db:
            for offset in range(count):
                db.add(
                    AuthAuditLog(
                        event_type="auth.login.failed",
                        created_at=now - timedelta(seconds=60 - offset),
                        details={
                            "reason": "invalid_credentials",
                            "phone_key": phone_key,
                            "client_ip": TEST_CLIENT_IP,
                        },
                    )
                )
            db.commit()

    def seed_refresh_rejections(self, count: int) -> None:
        """Seed rejected refresh attempts for this test's client IP."""
        now = datetime.now(timezone.utc)
        with self.session() as db:
            for offset in range(count):
                db.add(
                    AuthAuditLog(
                        event_type=REJECTED_EVENT,
                        created_at=now - timedelta(seconds=30 - offset),
                        details={
                            "reason": "invalid_refresh_token",
                            "client_ip": TEST_CLIENT_IP,
                        },
                    )
                )
            db.commit()

    def refresh_rejection_count(self) -> int:
        with self.session() as db:
            return int(
                db.scalar(
                    select(func.count())
                    .select_from(AuthAuditLog)
                    .where(
                        AuthAuditLog.event_type == REJECTED_EVENT,
                        AuthAuditLog.details.op("->>")("client_ip") == TEST_CLIENT_IP,
                    )
                )
                or 0
            )


@pytest.fixture
def http_env(
    test_engine: Engine, auth_settings: AuthSettings
) -> Generator[tuple[HttpAuthEnvironment, TestClient], None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()

    def session_factory() -> Session:
        # Savepoint mode: each request's commit only releases a savepoint, so
        # the fixture's outer rollback removes everything the test wrote.
        return Session(bind=connection, join_transaction_mode="create_savepoint")

    env = HttpAuthEnvironment(session_factory, auth_settings)
    env.ensure_roles("customer", "courier", "admin")

    def override_get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def override_settings() -> AuthSettings:
        return auth_settings

    def override_dispatcher() -> OtpDispatcher:
        return OtpDispatcher(env.whatsapp, env.sms)

    def override_client_ip() -> str:
        return TEST_CLIENT_IP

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


def _register_and_verify(env: HttpAuthEnvironment, client: TestClient) -> dict:
    phone = _unique_phone()
    env._phones.append(phone)
    response = client.post(
        "/auth/register",
        json={"phone": phone, "password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 202
    assert env.whatsapp.deliveries, "OTP delivery must have been dispatched"
    code = env.whatsapp.deliveries[-1][1]
    verified = client.post("/auth/verify-phone", json={"phone": phone, "code": code})
    assert verified.status_code == 200
    return verified.json()


def _login(client: TestClient, phone: str) -> dict:
    response = client.post(
        "/auth/login",
        json={"phone": phone, "password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 200
    return response.json()


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_register_returns_202_and_dispatches_otp(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone = _unique_phone()
    env._phones.append(phone)
    response = client.post(
        "/auth/register",
        json={"phone": phone, "password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 202
    body = response.json()
    assert body == {
        "detail": "If registration is available, a verification code was sent."
    }
    assert env.whatsapp.deliveries[-1][0] == phone
    assert "code" not in body and "otp" not in body


def test_register_persists_delivery_receipt_for_the_accepted_message(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    """A successful send must persist the provider message id for reconciliation.

    Without the receipt the acknowledgement (DEVICE/READ/ERROR) could never be
    matched back to the issued code, so a late failure would go unnoticed.
    """
    env, client = http_env
    phone = _unique_phone()
    env._phones.append(phone)
    response = client.post(
        "/auth/register",
        json={"phone": phone, "password": "correct-horse-battery-staple"},
    )
    assert response.status_code == 202

    with env.session() as db:
        code = db.scalar(
            select(PhoneVerificationCode).where(
                PhoneVerificationCode.phone_e164 == phone
            )
        )
        assert code is not None
        receipt = db.scalar(
            select(OtpDeliveryReceipt).where(OtpDeliveryReceipt.code_id == code.id)
        )
        assert receipt is not None
        assert receipt.provider == "whatsapp"
        assert receipt.status == "pending"
        assert receipt.ack == 1
        assert receipt.provider_message_id.startswith("3EB0")
        assert receipt.chat_id == f"{phone.lstrip('+')}@c.us"


class FailingOtpProvider:
    """Primary provider that rejects every delivery (simulated outage)."""

    enabled = True

    def send(
        self,
        phone_e164: str,
        code: str,
        *,
        message_id: str | None = None,
    ) -> None:
        raise OtpDeliveryError("simulated outage")


def test_failed_delivery_rolls_back_registration_and_otp_rows(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    """A provider failure must not leave a user, code, or burned send slot.

    This is the regression guard for the original silent-success bug: the code
    row was committed before the provider was called, so a failed WhatsApp send
    still produced a verifiable OTP. Delivery now happens first and the whole
    transaction is rolled back on failure.
    """
    env, client = http_env
    phone = _unique_phone()
    env._phones.append(phone)
    app.dependency_overrides[get_otp_dispatcher] = lambda: OtpDispatcher(
        FailingOtpProvider(), DisabledOtpProvider()
    )

    response = client.post(
        "/auth/register",
        json={"phone": phone, "password": "correct-horse-battery-staple"},
    )

    assert response.status_code == 503
    assert "could not send" in response.json()["detail"].lower()
    with env.session() as db:
        assert (
            db.scalar(
                select(func.count()).select_from(User).where(User.phone_e164 == phone)
            )
            == 0
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(PhoneVerificationCode)
                .where(PhoneVerificationCode.phone_e164 == phone)
            )
            == 0
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(PhoneVerificationLimit)
                .where(PhoneVerificationLimit.phone_e164 == phone)
            )
            == 0
        )


def test_duplicate_register_returns_same_generic_response(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    phone = user["phone_e164"]
    response = client.post(
        "/auth/register",
        json={"phone": phone, "password": "another-horse-battery-staple"},
    )
    assert response.status_code == 202
    assert response.json() == {
        "detail": "If registration is available, a verification code was sent."
    }


def test_verify_phone_returns_user_and_otp_is_single_use(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone = _unique_phone()
    env._phones.append(phone)
    client.post(
        "/auth/register",
        json={"phone": phone, "password": "correct-horse-battery-staple"},
    )
    code = env.whatsapp.deliveries[-1][1]
    first = client.post("/auth/verify-phone", json={"phone": phone, "code": code})
    assert first.status_code == 200
    body = first.json()
    assert body["phone_e164"] == phone
    assert body["status"] == "active"
    assert body["global_role"] == "customer"
    replay = client.post("/auth/verify-phone", json={"phone": phone, "code": code})
    assert replay.status_code == 400
    assert replay.json() == {"detail": "Phone verification failed."}


def test_verify_phone_wrong_code_is_generic_400(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone = _unique_phone()
    env._phones.append(phone)
    client.post(
        "/auth/register",
        json={"phone": phone, "password": "correct-horse-battery-staple"},
    )
    code = env.whatsapp.deliveries[-1][1]
    wrong = "000000" if code != "000000" else "000001"
    response = client.post("/auth/verify-phone", json={"phone": phone, "code": wrong})
    assert response.status_code == 400
    assert response.json() == {"detail": "Phone verification failed."}


def test_login_returns_token_pair_shape(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    body = _login(client, user["phone_e164"])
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


def test_login_failures_return_same_generic_401(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    wrong_password = client.post(
        "/auth/login",
        json={"phone": user["phone_e164"], "password": "totally-wrong-password"},
    )
    unknown_phone = client.post(
        "/auth/login",
        json={"phone": _unique_phone(), "password": "totally-wrong-password"},
    )
    assert wrong_password.status_code == unknown_phone.status_code == 401
    assert (
        wrong_password.json()
        == unknown_phone.json()
        == {"detail": "Invalid phone number or password."}
    )


def test_me_requires_and_accepts_bearer_token(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])
    missing = client.get("/auth/me")
    assert missing.status_code == 401
    garbage = client.get("/auth/me", headers=_auth("not-a-jwt"))
    assert garbage.status_code == 401
    ok = client.get("/auth/me", headers=_auth(tokens["access_token"]))
    assert ok.status_code == 200
    assert ok.json()["phone_e164"] == user["phone_e164"]


def test_refresh_rotates_tokens_and_reuse_is_rejected(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])
    rotated = client.post(
        "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert rotated.status_code == 200
    new_pair = rotated.json()
    assert new_pair["refresh_token"] != tokens["refresh_token"]
    assert new_pair["session_id"] == tokens["session_id"]
    reuse = client.post(
        "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert reuse.status_code == 401
    assert reuse.json() == {"detail": "Refresh session is unavailable."}
    me = client.get("/auth/me", headers=_auth(new_pair["access_token"]))
    assert me.status_code == 401


def test_invalid_refresh_token_is_generic_401(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    _, client = http_env
    response = client.post(
        "/auth/refresh",
        json={"refresh_token": "x" * 64},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Refresh session is unavailable."}


def test_logout_revokes_session(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])
    logout = client.post("/auth/logout", headers=_auth(tokens["access_token"]))
    assert logout.status_code == 200
    assert logout.json() == {"logged_out": True}
    me = client.get("/auth/me", headers=_auth(tokens["access_token"]))
    assert me.status_code == 401


def test_logout_all_revokes_every_session(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])
    second = _login(client, user["phone_e164"])
    response = client.post("/auth/logout-all", headers=_auth(second["access_token"]))
    assert response.status_code == 200
    assert response.json()["revoked_sessions"] >= 1
    me = client.get("/auth/me", headers=_auth(tokens["access_token"]))
    assert me.status_code == 401


def test_forgot_password_unknown_phone_is_generic_202(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    deliveries_before = len(env.whatsapp.deliveries) + len(env.sms.deliveries)
    response = client.post("/auth/forgot-password", json={"phone": _unique_phone()})
    assert response.status_code == 202
    assert response.json() == {
        "detail": "If the account is eligible, a reset code was sent."
    }
    deliveries_after = len(env.whatsapp.deliveries) + len(env.sms.deliveries)
    assert deliveries_after == deliveries_before


def test_resend_otp_within_delay_window_is_429(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    phone = _unique_phone()
    env._phones.append(phone)
    client.post(
        "/auth/register",
        json={"phone": phone, "password": "correct-horse-battery-staple"},
    )
    response = client.post(
        "/auth/resend-otp", json={"phone": phone, "purpose": "registration"}
    )
    assert response.status_code == 429
    assert response.json() == {"detail": "Please try again later."}


def test_admin_endpoints_require_admin_role(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])
    response = client.get("/admin/permissions", headers=_auth(tokens["access_token"]))
    assert response.status_code == 403
    assert response.json() == {"detail": "Insufficient permissions."}


def test_admin_can_suspend_user_and_their_session(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    admin_phone = env.create_verified_user(role_key="admin")
    admin_secret = env.enroll_admin_mfa(admin_phone)
    user = _register_and_verify(env, client)
    challenge = client.post(
        "/auth/login",
        json={
            "phone": admin_phone,
            "password": "correct-horse-battery-staple",
        },
    )
    assert challenge.status_code == 200
    admin_login = client.post(
        "/auth/mfa/verify",
        json={
            "challenge_token": challenge.json()["challenge_token"],
            "code": totp_code(admin_secret),
        },
    )
    assert admin_login.status_code == 200
    admin_tokens = admin_login.json()
    user_tokens = _login(client, user["phone_e164"])
    response = client.patch(
        f"/admin/users/{user['id']}/status",
        json={"status": "suspended"},
        headers=_auth(admin_tokens["access_token"]),
    )
    assert response.status_code == 200
    me = client.get("/auth/me", headers=_auth(user_tokens["access_token"]))
    assert me.status_code == 401
    login_again = client.post(
        "/auth/login",
        json={"phone": user["phone_e164"], "password": "correct-horse-battery-staple"},
    )
    assert login_again.status_code == 401


def test_validation_errors_return_422_without_detail_leak(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    _, client = http_env
    weak_password = "weak-pass-1"  # 11 characters: below the policy minimum
    response = client.post(
        "/auth/register", json={"phone": "123", "password": weak_password}
    )
    assert response.status_code == 422
    body = response.json()
    # The submitted password value is never echoed back (FastAPI's default
    # handler would include it as ``input``).
    assert weak_password not in str(body)
    assert all("input" not in error and "ctx" not in error for error in body["detail"])
    assert "traceback" not in str(body).lower()
    locations = [error["loc"] for error in body["detail"]]
    assert ["body", "phone"] in locations
    assert ["body", "password"] in locations


# ---------------------------------------------------------------------------
# M2 — login rate limiting over HTTP/ASGI
# ---------------------------------------------------------------------------


def test_login_is_throttled_after_five_failures(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    for _ in range(PHONE_MAX_FAILURES):
        response = client.post(
            "/auth/login",
            json={
                "phone": user["phone_e164"],
                "password": "wrong-horse-battery-staple",
            },
        )
        assert response.status_code == 401

    throttled = client.post(
        "/auth/login",
        json={
            "phone": user["phone_e164"],
            "password": "correct-horse-battery-staple",
        },
    )
    assert throttled.status_code == 429
    assert throttled.json() == {"detail": GENERIC_RATE_LIMIT_MESSAGE}
    assert int(throttled.headers["Retry-After"]) > 0


def test_throttled_response_is_identical_for_known_and_unknown_phones(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    unknown_phone = _unique_phone()
    env._phones.append(unknown_phone)

    bodies = []
    for phone, password in (
        (user["phone_e164"], "correct-horse-battery-staple"),
        (unknown_phone, "wrong-horse-battery-staple"),
    ):
        env.seed_login_failures(PHONE_MAX_FAILURES, phone=phone)
        response = client.post(
            "/auth/login", json={"phone": phone, "password": password}
        )
        assert response.status_code == 429
        bodies.append(response.json())
    # No account-existence signal and no password/credential echo.
    assert bodies[0] == bodies[1] == {"detail": GENERIC_RATE_LIMIT_MESSAGE}


def test_ip_limit_blocks_even_from_a_fresh_phone_number(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    env.seed_login_failures(30, phone=_unique_phone())
    response = client.post(
        "/auth/login",
        json={
            "phone": _unique_phone(),
            "password": "wrong-horse-battery-staple",
        },
    )
    assert response.status_code == 429
    assert response.json() == {"detail": GENERIC_RATE_LIMIT_MESSAGE}


# ---------------------------------------------------------------------------
# M11-4 — logout with the refresh token (after the access token expired)
# ---------------------------------------------------------------------------


def test_logout_with_refresh_token_revokes_the_session(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])

    # No Authorization header at all: the access token is treated as expired.
    logout = client.post(
        "/auth/logout", json={"refresh_token": tokens["refresh_token"]}
    )
    assert logout.status_code == 200
    assert logout.json() == {"logged_out": True}

    me = client.get("/auth/me", headers=_auth(tokens["access_token"]))
    assert me.status_code == 401
    refresh = client.post(
        "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refresh.status_code == 401


def test_logout_with_invalid_refresh_token_is_not_an_error(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    _, client = http_env
    response = client.post("/auth/logout", json={"refresh_token": "x" * 64})
    assert response.status_code == 200
    assert response.json() == {"logged_out": False}


def test_logout_without_any_credential_is_401(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    _, client = http_env
    response = client.post("/auth/logout")
    assert response.status_code == 401
    assert response.json() == {"detail": "Authentication required."}
    assert response.headers["www-authenticate"] == "Bearer"


def test_error_responses_never_echo_credentials(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])
    wrong = client.post(
        "/auth/login",
        json={"phone": user["phone_e164"], "password": "wrong-horse-battery-staple"},
    )
    invalid_refresh = client.post("/auth/refresh", json={"refresh_token": "y" * 64})
    for response in (wrong, invalid_refresh):
        body = str(response.json())
        assert "wrong-horse-battery-staple" not in body
        assert tokens["access_token"] not in body
        assert tokens["refresh_token"] not in body
        assert "argon2" not in body


# ---------------------------------------------------------------------------
# Refresh rate limiting over HTTP/ASGI
# ---------------------------------------------------------------------------


def test_malformed_refresh_tokens_are_rejected_and_counted(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    before = env.refresh_rejection_count()
    for token in ("", "short", "a" * 40, "x" * 64 + "!"):
        response = client.post("/auth/refresh", json={"refresh_token": token})
        assert response.status_code == 401
        assert response.json() == {"detail": "Refresh session is unavailable."}
    assert env.refresh_rejection_count() == before + 4


def test_unknown_refresh_token_is_counted_once(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    response = client.post("/auth/refresh", json={"refresh_token": "a" * 64})
    assert response.status_code == 401
    assert env.refresh_rejection_count() == 1
    with env.session() as db:
        details = db.scalar(
            select(AuthAuditLog.details).where(
                AuthAuditLog.event_type == REJECTED_EVENT,
                AuthAuditLog.details.op("->>")("client_ip") == TEST_CLIENT_IP,
            )
        )
    assert details is not None
    assert "a" * 64 not in str(details)
    assert set(details) == {"reason", "client_ip"}


def test_ip_limit_blocks_refresh_but_does_not_revoke_the_session(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])
    env.seed_refresh_rejections(INVALID_IP_LIMIT)

    blocked = client.post(
        "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert blocked.status_code == 429
    assert blocked.json() == {"detail": "Too many attempts. Please try again later."}
    assert int(blocked.headers["Retry-After"]) > 0

    # The session must still be usable: rate limiting never revokes.
    me = client.get("/auth/me", headers=_auth(tokens["access_token"]))
    assert me.status_code == 200


def test_session_rotation_budget_returns_429_without_revoking(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])

    rotated = tokens
    for _ in range(SESSION_ROTATION_LIMIT):
        response = client.post(
            "/auth/refresh", json={"refresh_token": rotated["refresh_token"]}
        )
        assert response.status_code == 200
        rotated = response.json()

    blocked = client.post(
        "/auth/refresh", json={"refresh_token": rotated["refresh_token"]}
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    # The current token is untouched and the session is still active.
    me = client.get("/auth/me", headers=_auth(rotated["access_token"]))
    assert me.status_code == 200


def test_legitimate_refresh_is_not_limited(
    http_env: tuple[HttpAuthEnvironment, TestClient],
) -> None:
    env, client = http_env
    user = _register_and_verify(env, client)
    tokens = _login(client, user["phone_e164"])
    for _ in range(3):
        response = client.post(
            "/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
        )
        assert response.status_code == 200
        tokens = response.json()
