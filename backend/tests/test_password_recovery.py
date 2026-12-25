"""اختبارات استعادة كلمة مرور العميل (Customer Password Recovery)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.api.routes.auth import forgot_password, reset_password_route
from app.core.auth_settings import AuthSettings
from app.models.authentication import (
    AuthAuditLog,
    RefreshSession,
)
from app.models.identity import Role, User
from app.schemas.auth import ForgotPasswordRequest, ResetPasswordRequest
from app.services.auth import (
    AuthenticationRejected,
    OtpRequest,
    login,
    request_otp,
    reset_password,
)
from app.services.otp import (
    DisabledOtpProvider,
    FakeOtpProvider,
    InvalidOtp,
    OtpDispatcher,
    OtpRateLimited,
)
from app.services.password import verify_password
from app.services.sessions import create_session_and_refresh
from app.services.tokens import create_access_token, decode_access_token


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


@pytest.fixture
def auth_settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"o" * 32,
    )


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


def _verified_customer(
    session: Session, phone: str = "+962790000201"
) -> User:
    roles = _seed_roles(session)
    user = User(
        phone_e164=phone,
        password_hash="existing-hash",
        role_id=roles["customer"].id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _inactive_customer(session: Session, phone: str = "+962790000202") -> User:
    roles = _seed_roles(session)
    user = User(
        phone_e164=phone,
        password_hash="existing-hash",
        role_id=roles["customer"].id,
        status="suspended",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _unverified_customer(session: Session, phone: str = "+962790000203") -> User:
    roles = _seed_roles(session)
    user = User(
        phone_e164=phone,
        password_hash="existing-hash",
        role_id=roles["customer"].id,
        status="active",
        phone_verified_at=None,
    )
    session.add(user)
    session.flush()
    return user


# --- request_otp for password_reset ---


def test_request_otp_registered_active_verified_user_sends_otp(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """المستخدم المسجل والنشط والمُوثق الهاتف يحصل على رمز OTP."""
    user = _verified_customer(db_session)

    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )

    assert result.record is not None
    assert result.code is not None
    assert result.record.purpose == "password_reset"
    assert result.record.user_id == user.id


def test_request_otp_unregistered_phone_returns_generic_success(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """رقم هاتف غير مسجل: لا يكشف ما إذا كان الرقم موجوداً أم لا."""

    result = request_otp(
        db_session, "+962790000999", "password_reset", auth_settings
    )

    # No error raised; response shape is identical regardless of user existence.
    assert isinstance(result, OtpRequest)


def test_request_otp_inactive_user_returns_generic_success(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """المستخدم غير النشط: رسالة عامة دون كشف الحالة."""
    _inactive_customer(db_session)

    result = request_otp(
        db_session, "+962790000202", "password_reset", auth_settings
    )

    assert result.record is None
    assert result.code is None


def test_request_otp_unverified_user_returns_generic_success(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """المستخدم غير موثق الهاتف: رسالة عامة."""
    _unverified_customer(db_session)

    result = request_otp(
        db_session, "+962790000203", "password_reset", auth_settings
    )

    assert result.record is None
    assert result.code is None


def test_request_otp_purpose_is_password_reset_isolated(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """رمز OTP للاستعادة مرتبط بغرض password_reset ولا يختلط بتسجيل الدخول."""
    user = _verified_customer(db_session)

    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )

    assert result.record.purpose == "password_reset"
    assert result.record.user_id == user.id


# --- reset_password ---


def test_reset_password_with_valid_otp_changes_password_and_revokes_sessions(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """رمز OTP صحيح: يتم تغيير كلمة المرور وإبطال الجلسات القديمة."""
    user = _verified_customer(db_session)
    refresh_session, _ = create_session_and_refresh(db_session, user)
    db_session.flush()

    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )
    code = result.code
    assert code is not None

    reset_password(
        db_session,
        user.phone_e164,
        code,
        "NewCorrectPassword123!",
        auth_settings,
    )

    # Password updated with argon2
    updated = db_session.get(User, user.id)
    assert verify_password(updated.password_hash, "NewCorrectPassword123!")
    assert not verify_password(updated.password_hash, "old-password")

    # Old session revoked
    active = db_session.scalar(
        select(func.count(RefreshSession.id)).where(
            RefreshSession.user_id == user.id,
            RefreshSession.revoked_at.is_(None),
        )
    )
    assert active == 0


def test_reset_password_with_wrong_otp_rejected(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """رمز OTP خاطئ: يتم رفض إعادة التعيين."""
    user = _verified_customer(db_session)
    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )
    code = result.code
    wrong_code = "000000" if code != "000000" else "000001"

    with pytest.raises(InvalidOtp):
        reset_password(
            db_session,
            user.phone_e164,
            wrong_code,
            "NewCorrectPassword123!",
            auth_settings,
        )

    # Password unchanged
    unchanged = db_session.get(User, user.id)
    assert not verify_password(unchanged.password_hash, "NewCorrectPassword123!")


def test_reset_password_for_nonexistent_user_rejected(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """مستخدم غير موجود: يتم رفض إعادة التعيين."""
    result = request_otp(
        db_session, "+962790000999", "password_reset", auth_settings
    )
    # Regardless of whether the user exists, no error is raised at request time.
    assert isinstance(result, OtpRequest)

    with pytest.raises((AuthenticationRejected, InvalidOtp)):
        reset_password(
            db_session,
            "+962790000999",
            "000000",
            "NewCorrectPassword123!",
            auth_settings,
        )


def test_reset_password_registration_otp_cannot_be_used(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """رمز OTP لغرض التسجيل لا يمكن استخدامه لاستعادة كلمة المرور."""
    user = _verified_customer(db_session)
    result = request_otp(
        db_session, user.phone_e164, "registration", auth_settings
    )
    reg_code = result.code

    with pytest.raises(InvalidOtp):
        reset_password(
            db_session,
            user.phone_e164,
            reg_code,
            "NewCorrectPassword123!",
            auth_settings,
        )


def test_reset_password_rate_limited_after_failures(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """فشل التحقق المتكرر يؤدي إلى تقييد المعدل."""
    user = _verified_customer(db_session)
    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )
    code = result.code
    wrong_code = "000000" if code != "000000" else "000001"

    # Exhaust attempts via wrong OTP verification
    for _ in range(10):
        try:
            reset_password(
                db_session,
                user.phone_e164,
                wrong_code,
                "NewCorrectPassword123!",
                auth_settings,
            )
        except (InvalidOtp, OtpRateLimited):
            pass

    # Next attempt should be rate limited
    with pytest.raises(OtpRateLimited):
        reset_password(
            db_session,
            user.phone_e164,
            code,
            "NewCorrectPassword123!",
            auth_settings,
        )


# --- Login after reset ---


def test_login_with_old_password_fails_after_reset(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """كلمة المرور القديمة تُرفض بعد إعادة التعيين."""
    user = _verified_customer(db_session)
    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )
    code = result.code

    reset_password(
        db_session,
        user.phone_e164,
        code,
        "NewCorrectPassword123!",
        auth_settings,
    )

    with pytest.raises(AuthenticationRejected):
        login(db_session, user.phone_e164, "old-password", auth_settings)


def test_login_with_new_password_succeeds_after_reset(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """كلمة المرور الجديدة تعمل لتسجيل الدخول بعد إعادة التعيين."""
    user = _verified_customer(db_session)
    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )
    code = result.code

    reset_password(
        db_session,
        user.phone_e164,
        code,
        "NewCorrectPassword123!",
        auth_settings,
    )

    result = login(
        db_session, user.phone_e164, "NewCorrectPassword123!", auth_settings
    )
    assert result.pair is not None
    assert result.pair.session_id is not None
    assert result.pair.access_token is not None


def test_access_token_invalid_after_password_reset(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """رمز الوصول السابق يصبح غير صالح بعد إعادة تعيين كلمة المرور."""
    user = _verified_customer(db_session)
    refresh_session, _ = create_session_and_refresh(db_session, user)
    access, _ = create_access_token(user.id, refresh_session.id, auth_settings)
    db_session.flush()

    # Verify token works before reset
    claims = decode_access_token(access, auth_settings)
    assert claims["sub"] == str(user.id)

    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )
    code = result.code
    reset_password(
        db_session,
        user.phone_e164,
        code,
        "NewCorrectPassword123!",
        auth_settings,
    )

    # Token should be rejected because session is revoked
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=access)
    with pytest.raises(HTTPException) as exc:
        get_current_user(credentials, db_session, auth_settings)
    assert exc.value.status_code == 401


# --- Route-level tests ---


def test_forgot_password_route_generic_response(
    db_session: Session, auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """endpoint忘记 كلمة المرور يستجيب بشكل عام regardless من وجود الحساب."""
    monkeypatch.setenv("SOFRA_TESTING", "1")
    fake = FakeOtpProvider()
    dispatcher = OtpDispatcher(fake, FakeOtpProvider())

    # Registered user
    user = _verified_customer(db_session)
    result = forgot_password(
        ForgotPasswordRequest(phone=user.phone_e164),
        db_session,
        auth_settings,
        dispatcher,
    )
    assert "detail" in result
    assert len(fake.deliveries) == 1

    # Unregistered user - same generic response, no delivery
    fake.deliveries.clear()
    result = forgot_password(
        ForgotPasswordRequest(phone="+962790000999"),
        db_session,
        auth_settings,
        dispatcher,
    )
    assert "detail" in result


def test_reset_password_route_success(
    db_session: Session, auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """endpoint إعادة تعيين كلمة المرور ينجح مع رمز OTP صحيح."""
    monkeypatch.setenv("SOFRA_TESTING", "1")
    user = _verified_customer(db_session)
    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )
    code = result.code

    result = reset_password_route(
        ResetPasswordRequest(
            phone=user.phone_e164, code=code, new_password="NewCorrectPassword123!"
        ),
        db_session,
        auth_settings,
    )
    assert result["detail"] == "Password reset successfully."


def test_audit_event_records_password_reset(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """حدث التدقيق يسجل إعادة تعيين كلمة المرور."""
    user = _verified_customer(db_session)
    result = request_otp(
        db_session, user.phone_e164, "password_reset", auth_settings
    )
    code = result.code

    reset_password(
        db_session,
        user.phone_e164,
        code,
        "NewCorrectPassword123!",
        auth_settings,
    )

    events = db_session.scalars(
        select(AuthAuditLog).where(AuthAuditLog.event_type == "auth.password.reset")
    ).all()
    assert len(events) >= 1
    assert any(e.subject_user_id == user.id for e in events)


# --- WhatsApp delivery failure in route ---


def test_forgot_password_route_whatsapp_failure_returns_503(
    db_session: Session, auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """عند تعطل WAHA، يتم إرجاع خطأ 503 ولا يُزعم نجاح الاستعادة."""
    monkeypatch.setenv("SOFRA_TESTING", "1")

    from app.services.otp import OtpDeliveryError

    class FailingProvider:
        enabled = True

        def send(self, phone: str, code: str, message_id: str | None = None) -> None:
            raise OtpDeliveryError("WhatsApp gateway unreachable")

    dispatcher = OtpDispatcher(FailingProvider(), DisabledOtpProvider())
    user = _verified_customer(db_session)

    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        forgot_password(
            ForgotPasswordRequest(phone=user.phone_e164),
            db_session,
            auth_settings,
            dispatcher,
        )
    assert exc.value.status_code == 503
