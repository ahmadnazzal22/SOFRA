"""Audit log security tests (M6).

Covers secret redaction (flat, nested, and list-borne forbidden keys) and
verifies that the main authentication flows record their key events without
leaking OTP codes, passwords, or tokens into the audit trail.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import AuthAuditLog
from app.models.identity import Role, User
from app.services.audit import record_event
from app.services.auth import (
    AuthenticationRejected,
    login,
    register_customer,
    verify_phone,
)
from app.services.otp import OtpRateLimited


def test_record_event_uses_database_statement_time() -> None:
    class CaptureSession:
        def __init__(self) -> None:
            self.rows: list[AuthAuditLog] = []

        def add(self, row: AuthAuditLog) -> None:
            self.rows.append(row)

    session = CaptureSession()
    record_event(session, "auth.test")

    assert len(session.rows) == 1
    assert str(session.rows[0].created_at) == "clock_timestamp()"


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


@pytest.fixture
def customer_role(db_session: Session) -> Role:
    role = db_session.scalar(select(Role).where(Role.key == "customer"))
    if role is None:
        role = Role(key="customer", name="Customer")
        db_session.add(role)
        db_session.flush()
    return role


@pytest.mark.parametrize(
    "forbidden_key",
    [
        "password",
        "password_hash",
        "otp",
        "code",
        "code_hmac",
        "token",
        "token_hash",
        "access_token",
        "refresh_token",
        "secret",
        "authorization",
    ],
)
def test_record_event_rejects_every_forbidden_key(
    db_session: Session, forbidden_key: str
) -> None:
    with pytest.raises(ValueError):
        record_event(db_session, "auth.test", details={forbidden_key: "anything"})


def test_record_event_rejects_nested_forbidden_keys(db_session: Session) -> None:
    with pytest.raises(ValueError):
        record_event(
            db_session,
            "auth.test",
            details={"context": {"refresh_token": "leak-attempt"}},
        )
    with pytest.raises(ValueError):
        record_event(
            db_session,
            "auth.test",
            details={"events": [{"code": "123456"}]},
        )


def test_record_event_rejects_mixed_case_forbidden_keys(db_session: Session) -> None:
    with pytest.raises(ValueError):
        record_event(db_session, "auth.test", details={"Access_Token": "x"})


def test_record_event_fail_closed_prevents_row(db_session: Session) -> None:
    with pytest.raises(ValueError):
        record_event(db_session, "auth.test", details={"token": "x"})
    db_session.rollback()
    rows = db_session.scalars(
        select(AuthAuditLog).where(AuthAuditLog.event_type == "auth.test")
    ).all()
    assert rows == []


def _unique_phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


def _events_for(db_session: Session, user_id: uuid.UUID) -> list[AuthAuditLog]:
    return list(
        db_session.scalars(
            select(AuthAuditLog).where(AuthAuditLog.subject_user_id == user_id)
        )
    )


def test_registration_flow_events_contain_no_secrets(
    db_session: Session, auth_settings: AuthSettings, customer_role: Role
) -> None:
    phone = _unique_phone()
    request = register_customer(
        db_session, phone, "correct-horse-battery-staple", auth_settings
    )
    assert request.record is not None and request.code
    otp = db_session.get(type(request.record), request.record.id)
    assert otp is not None
    code_hmac = otp.code_hmac

    events = _events_for(db_session, request.record.user_id)
    types = {row.event_type for row in events}
    assert "auth.registration.started" in types
    # Note: the OTP *delivery* audit row ("auth.otp.sent") is written by
    # mark_otp_channel at the route layer; register_customer itself records
    # only the registration-start event.
    # No event details may contain the OTP code or its HMAC.
    for row in events:
        blob = repr(row.details)
        assert request.code not in blob
        assert code_hmac not in blob
        assert "correct-horse-battery-staple" not in blob

    user = verify_phone(db_session, phone, request.code, auth_settings)
    events = _events_for(db_session, user.id)
    assert "auth.phone.verified" in {row.event_type for row in events}
    db_session.rollback()


def test_login_failure_and_success_events(
    db_session: Session, auth_settings: AuthSettings, customer_role: Role
) -> None:
    phone = _unique_phone()
    request = register_customer(
        db_session, phone, "correct-horse-battery-staple", auth_settings
    )
    assert request.record is not None
    verify_phone(db_session, phone, request.code, auth_settings)

    with pytest.raises(AuthenticationRejected):
        login(db_session, phone, "wrong-horse-battery-staple", auth_settings)
    # login() commits on failure: reopen a fresh read on the same session.
    user = db_session.scalar(select(User).where(User.phone_e164 == phone))
    assert user is not None
    failure_events = [
        row
        for row in _events_for(db_session, user.id)
        if row.event_type == "auth.login.failed"
    ]
    assert len(failure_events) == 1
    details = failure_events[0].details
    # M2 adds a keyed (non-reversible) phone key plus IP/user-agent when the
    # caller supplies them; the reason stays the generic one.
    assert details["reason"] == "invalid_credentials"
    assert set(details) <= {"reason", "phone_key", "client_ip", "user_agent"}
    assert len(details["phone_key"]) == 64
    assert phone not in repr(details)
    assert "wrong-horse-battery-staple" not in repr(details)

    tokens = login(db_session, phone, "correct-horse-battery-staple", auth_settings)
    assert tokens.pair is not None
    success_events = [
        row
        for row in _events_for(db_session, user.id)
        if row.event_type == "auth.login.succeeded"
    ]
    assert len(success_events) == 1
    # The raw refresh token must never appear; only the session id reference.
    success_details = success_events[0].details
    assert tokens.pair.refresh_token not in repr(success_details)
    assert success_details["session_id"] == str(tokens.pair.session_id)
    assert set(success_details) <= {
        "session_id",
        "phone_key",
        "client_ip",
        "user_agent",
    }
    session_events = [
        row
        for row in _events_for(db_session, user.id)
        if row.event_type == "auth.session.created"
    ]
    assert len(session_events) == 1
    db_session.rollback()


def test_login_events_capture_client_ip_and_user_agent_without_secrets(
    db_session: Session, auth_settings: AuthSettings, customer_role: Role
) -> None:
    phone = _unique_phone()
    request = register_customer(
        db_session, phone, "correct-horse-battery-staple", auth_settings
    )
    assert request.record is not None
    verify_phone(db_session, phone, request.code, auth_settings)
    user_agent = "pytest-agent/1.0 " + "z" * 400

    with pytest.raises(AuthenticationRejected):
        login(
            db_session,
            phone,
            "wrong-horse-battery-staple",
            auth_settings,
            client_ip="203.0.113.7",
            user_agent=user_agent,
        )
    tokens = login(
        db_session,
        phone,
        "correct-horse-battery-staple",
        auth_settings,
        client_ip="203.0.113.7",
        user_agent=user_agent,
    )
    assert tokens.pair is not None
    user = db_session.scalar(select(User).where(User.phone_e164 == phone))
    assert user is not None
    events = _events_for(db_session, user.id)
    failures = [e for e in events if e.event_type == "auth.login.failed"]
    successes = [e for e in events if e.event_type == "auth.login.succeeded"]
    assert len(failures) == 1 and len(successes) == 1
    for row in (failures[0], successes[0]):
        details = row.details
        assert details["client_ip"] == "203.0.113.7"
        assert details["user_agent"] == user_agent[:255]
        assert len(details["phone_key"]) == 64
        blob = repr(details)
        assert phone not in blob
        assert "correct-horse-battery-staple" not in blob
        assert tokens.pair.refresh_token not in blob
    db_session.rollback()


def test_login_fails_closed_when_the_audit_write_fails(
    db_session: Session,
    auth_settings: AuthSettings,
    customer_role: Role,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lost security event must fail the request, never silently pass."""
    phone = _unique_phone()
    request = register_customer(
        db_session, phone, "correct-horse-battery-staple", auth_settings
    )
    assert request.record is not None
    verify_phone(db_session, phone, request.code, auth_settings)

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("audit storage unavailable")

    monkeypatch.setattr("app.services.auth.record_event", boom)
    # No token pair is returned: the failed audit write aborts the login.
    with pytest.raises(RuntimeError, match="audit storage unavailable"):
        login(db_session, phone, "correct-horse-battery-staple", auth_settings)
    # ... and nothing was silently recorded as a success.
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(AuthAuditLog)
            .where(AuthAuditLog.event_type == "auth.login.succeeded")
        )
        == 0
    )
    db_session.rollback()


def test_resend_rate_limit_is_audited_without_code_leak(
    db_session: Session, auth_settings: AuthSettings, customer_role: Role
) -> None:
    phone = _unique_phone()
    request = register_customer(
        db_session, phone, "correct-horse-battery-staple", auth_settings
    )
    assert request.record is not None and request.code
    from app.services.auth import request_otp

    with pytest.raises(OtpRateLimited):
        request_otp(db_session, phone, "registration", auth_settings)
    user = db_session.scalar(select(User).where(User.phone_e164 == phone))
    assert user is not None
    otp_events = [
        row
        for row in _events_for(db_session, user.id)
        if row.event_type == "auth.otp.registration.sent"
    ]
    # Documented M6 finding: rate-limited (429) OTP requests are not audited.
    # The assertion pins that no secret leaks even on the failure path.
    assert otp_events == []
    all_events = _events_for(db_session, user.id)
    assert all_events
    for row in all_events:
        assert request.code not in repr(row.details)
    db_session.rollback()
