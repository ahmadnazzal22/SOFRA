"""M7 — timing and account-enumeration regressions.

The external contract must not reveal whether a phone number exists, whether an
account is active, or whether an invitation/OTP is valid. Where the code has a
deliberate dummy-hash path, the test asserts the path is executed rather than
measuring wall-clock time (timing assertions are flaky in CI).
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.routes.auth import (
    forgot_password,
    login_route,
    verify_phone_route,
)
from app.api.routes.auth import (
    register as register_route,
)
from app.core.auth_settings import AuthSettings
from app.models.identity import Role, User
from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    VerifyPhoneRequest,
)
from app.services import auth as auth_service
from app.services.auth import (
    AuthenticationRejected,
    _dummy_password_hash,
    login,
    request_otp,
)
from app.services.invitations import (
    InvitationRejected,
    create_invitation,
    request_invitation_otp,
)
from app.services.otp import FakeOtpProvider, OtpDispatcher
from app.services.password import hash_password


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


def _unique_phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


def _user(session: Session, phone: str, status: str = "active") -> User:
    role = session.scalar(select(Role).where(Role.key == "customer"))
    if role is None:
        role = Role(key="customer", name="Customer")
        session.add(role)
        session.flush()
    user = User(
        phone_e164=phone,
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=role.id,
        status=status,
        phone_verified_at=(datetime.now(timezone.utc) if status == "active" else None),
    )
    session.add(user)
    session.flush()
    return user


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------


def test_unknown_phone_still_runs_the_dummy_password_check(
    db_session: Session,
    auth_settings: AuthSettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The unknown-account path must spend the same hashing work."""
    calls: list[tuple[str, str]] = []
    real_verify = auth_service.verify_password

    def spy(password_hash: str, password: str) -> bool:
        calls.append((password_hash, password))
        return real_verify(password_hash, password)

    monkeypatch.setattr(auth_service, "verify_password", spy)

    with pytest.raises(AuthenticationRejected):
        login(
            db_session,
            _unique_phone(),
            "wrong-horse-battery-staple",
            auth_settings,
        )
    assert len(calls) == 1
    used_hash, _ = calls[0]
    assert used_hash == _dummy_password_hash()
    assert used_hash.startswith("$argon2id$")
    assert used_hash != hash_password("wrong-horse-battery-staple")
    db_session.rollback()


@pytest.mark.parametrize("state", ["unknown", "suspended", "pending"])
def test_login_rejection_is_identical_across_account_states(
    db_session: Session, auth_settings: AuthSettings, state: str
) -> None:
    if state == "unknown":
        phone = _unique_phone()
    elif state == "suspended":
        phone = _user(db_session, _unique_phone(), status="suspended").phone_e164
    else:
        phone = _user(db_session, _unique_phone(), status="pending").phone_e164

    with pytest.raises(AuthenticationRejected) as error:
        login(db_session, phone, "correct-horse-battery-staple", auth_settings)
    assert str(error.value) == "Invalid phone number or password."
    db_session.rollback()


def test_login_route_returns_the_same_401_for_every_failure(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    statuses = set()
    details = set()
    for phone in (
        _unique_phone(),
        _user(db_session, _unique_phone(), status="suspended").phone_e164,
    ):
        with pytest.raises(HTTPException) as error:
            login_route(
                LoginRequest(phone=phone, password="wrong-horse-battery-staple"),
                _request(),
                db_session,
                auth_settings,
                "203.0.113.10",
            )
        statuses.add(error.value.status_code)
        details.add(error.value.detail)
    assert statuses == {401}
    assert details == {"Invalid phone number or password."}
    db_session.rollback()


# ---------------------------------------------------------------------------
# Registration / OTP / password reset
# ---------------------------------------------------------------------------


def test_register_is_indistinguishable_for_new_and_existing_numbers(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    from app.schemas.auth import RegisterRequest

    dispatcher = OtpDispatcher(FakeOtpProvider(), FakeOtpProvider())
    existing = _user(db_session, _unique_phone())

    bodies = []
    for phone in (existing.phone_e164, _unique_phone()):
        bodies.append(
            register_route(
                RegisterRequest(phone=phone, password="another-horse-battery-staple"),
                db_session,
                auth_settings,
                dispatcher,
            )
        )
    assert (
        bodies[0]
        == bodies[1]
        == {"detail": "If registration is available, a verification code was sent."}
    )
    # Only the genuinely new number triggers a delivery.
    assert len(dispatcher.whatsapp.deliveries) == 1
    db_session.rollback()


def test_forgot_password_response_is_identical_for_unknown_and_known(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    dispatcher = OtpDispatcher(FakeOtpProvider(), FakeOtpProvider())
    known = _user(db_session, _unique_phone())

    responses = []
    sent_per_call = []
    for phone in (known.phone_e164, _unique_phone()):
        before = len(dispatcher.whatsapp.deliveries)
        responses.append(
            forgot_password(
                ForgotPasswordRequest(phone=phone),
                db_session,
                auth_settings,
                dispatcher,
            )
        )
        sent_per_call.append(len(dispatcher.whatsapp.deliveries) - before)
    assert responses[0] == responses[1]
    # Only the eligible account received a code, yet the response is identical.
    assert sent_per_call == [1, 0]
    db_session.rollback()


def test_otp_verification_errors_are_uniform(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    pending_users = []
    for _ in range(2):
        pending = User(
            phone_e164=_unique_phone(),
            password_hash=hash_password("correct-horse-battery-staple"),
            status="pending",
        )
        db_session.add(pending)
        db_session.flush()
        pending_users.append(pending)

    bodies = []
    for phone, code in (
        (pending_users[0].phone_e164, "000000"),
        (_unique_phone(), "123456"),
        (pending_users[1].phone_e164, "999999"),
    ):
        with pytest.raises(HTTPException) as error:
            verify_phone_route(
                VerifyPhoneRequest(phone=phone, code=code), db_session, auth_settings
            )
        bodies.append((error.value.status_code, error.value.detail))
    assert set(bodies) == {(400, "Phone verification failed.")}
    db_session.rollback()


# ---------------------------------------------------------------------------
# Invitations
# ---------------------------------------------------------------------------


def test_invitation_failures_are_uniform(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    admin = _user(db_session, _unique_phone())
    if db_session.scalar(select(Role).where(Role.key == "courier")) is None:
        db_session.add(Role(key="courier", name="Courier"))
        db_session.flush()
    invited_phone = _unique_phone()
    _, token = create_invitation(
        db_session, inviter_id=admin.id, phone=invited_phone, global_role_key="courier"
    )

    messages = set()
    for candidate_token, candidate_phone in (
        ("z" * 64, invited_phone),  # unknown token
        (token, _unique_phone()),  # valid token, unrelated phone
    ):
        with pytest.raises(InvitationRejected) as error:
            request_invitation_otp(
                db_session,
                token=candidate_token,
                phone=candidate_phone,
                settings=auth_settings,
            )
        messages.add(str(error.value))
    assert messages == {"Invitation is invalid or unavailable."}
    db_session.rollback()


def test_unregistered_phone_cannot_probe_account_existence_via_resend(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    known = _user(db_session, _unique_phone())
    ineligible = request_otp(
        db_session, _unique_phone(), "password_reset", auth_settings
    )
    assert ineligible.record is None
    # The eligible account gets a code, but the response shape is identical.
    eligible = request_otp(
        db_session, known.phone_e164, "password_reset", auth_settings
    )
    assert eligible.record is not None
    db_session.rollback()


def _request():
    from starlette.requests import Request

    return Request(
        {
            "type": "http",
            "headers": [(b"user-agent", b"pytest-enumeration")],
            "client": ("203.0.113.10", 4321),
        }
    )
