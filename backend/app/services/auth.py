from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import PhoneVerificationCode
from app.models.identity import Role, User
from app.services.audit import record_event
from app.services.login_rate_limit import (
    enforce_login_rate_limit,
    login_audit_details,
)
from app.services.mfa_auth import (
    MfaLoginChallenge,
    MfaLoginRateLimited,
    MfaLoginRejected,
    MfaSessionTokens,
    create_admin_enrollment_login_challenge,
    create_admin_login_challenge,
    verify_admin_login_challenge,
)
from app.services.otp import issue_otp, verify_otp
from app.services.password import hash_password, password_needs_rehash, verify_password
from app.services.phone import normalize_phone
from app.services.refresh import rotate_refresh_token
from app.services.sessions import create_session_and_refresh, revoke_all_sessions
from app.services.tokens import create_access_token


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    return hash_password("sofra-dummy-password-for-timing-check")


class AuthenticationRejected(ValueError):
    pass


@dataclass(frozen=True)
class LoginResult:
    pair: TokenPair | None = None
    challenge: MfaLoginChallenge | None = None
    requires_password_change: bool = False


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_at: int
    session_id: uuid.UUID


@dataclass(frozen=True)
class OtpRequest:
    record: PhoneVerificationCode | None
    code: str | None


def register_customer(
    session: Session, phone: str, password: str, settings: AuthSettings
) -> OtpRequest:
    phone_e164 = normalize_phone(phone)
    customer_role = session.scalar(select(Role).where(Role.key == "customer"))
    if customer_role is None:
        raise RuntimeError("The customer role has not been provisioned.")
    password_hash = hash_password(password)
    result = session.execute(
        insert(User)
        .values(
            phone_e164=phone_e164,
            password_hash=password_hash,
            role_id=customer_role.id,
            status="pending",
        )
        .on_conflict_do_nothing(index_elements=["phone_e164"])
        .returning(User.id)
    )
    user_id = result.scalar_one_or_none()
    if user_id is None:
        return OtpRequest(record=None, code=None)
    record_event(
        session,
        "auth.registration.started",
        subject_user_id=user_id,
        details={"method": "phone"},
    )
    record, code = issue_otp(
        session, phone_e164, "registration", settings, user_id=user_id
    )
    return OtpRequest(record=record, code=code)


def request_otp(
    session: Session,
    phone: str,
    purpose: str,
    settings: AuthSettings,
) -> OtpRequest:
    phone_e164 = normalize_phone(phone)
    user = session.scalar(select(User).where(User.phone_e164 == phone_e164))
    if purpose == "password_reset":
        if user is None or user.status != "active" or user.phone_verified_at is None:
            return OtpRequest(record=None, code=None)
    elif purpose == "registration":
        if user is not None and user.status == "active":
            return OtpRequest(record=None, code=None)
    else:
        raise ValueError("Unsupported OTP purpose.")
    record, code = issue_otp(
        session,
        phone_e164,
        purpose,
        settings,
        user_id=user.id if user else None,
    )
    record_event(
        session,
        f"auth.otp.{purpose}.sent",
        subject_user_id=user.id if user else None,
        details={"channel": "pending"},
    )
    return OtpRequest(record=record, code=code)


def mark_otp_channel(session: Session, record_id: uuid.UUID, channel: str) -> None:
    # Locked, non-stale read (same rationale as consume_failed_delivery):
    # an explicit SELECT ... FOR UPDATE with populate_existing replaces
    # session.get(), which would hand back a cached row without locking.
    record = session.scalar(
        select(PhoneVerificationCode)
        .where(PhoneVerificationCode.id == record_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if record is None or record.consumed_at is not None:
        return
    record.channel = channel
    record_event(
        session,
        "auth.otp.sent",
        subject_user_id=record.user_id,
        details={"channel": channel, "purpose": record.purpose},
    )


def verify_phone(
    session: Session, phone: str, code: str, settings: AuthSettings
) -> User:
    phone_e164 = normalize_phone(phone)
    user = session.scalar(
        select(User).where(User.phone_e164 == phone_e164).with_for_update()
    )
    if user is None or user.status != "pending":
        raise AuthenticationRejected("Verification is unavailable.")
    verify_otp(
        session,
        phone_e164,
        "registration",
        code,
        settings,
        user_id=user.id,
    )
    user.phone_verified_at = datetime.now(timezone.utc)
    user.status = "active"
    record_event(
        session,
        "auth.phone.verified",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"method": "otp"},
    )
    return user


def login(
    session: Session,
    phone: str,
    password: str,
    settings: AuthSettings,
    *,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> LoginResult:
    phone_e164 = normalize_phone(phone)
    # M2: throttle before any credential work (no DB lookup, no Argon2), so a
    # blocked caller learns nothing about the account and costs no hashing.
    enforce_login_rate_limit(
        session, phone_e164=phone_e164, settings=settings, client_ip=client_ip
    )
    audit_context = login_audit_details(
        phone_e164, settings, client_ip=client_ip, user_agent=user_agent
    )
    user = session.scalar(
        select(User).where(User.phone_e164 == phone_e164).with_for_update()
    )
    if user is None:
        verify_password(_dummy_password_hash(), password)
        record_event(
            session,
            "auth.login.failed",
            details={"reason": "invalid_credentials", **audit_context},
        )
        session.commit()
        raise AuthenticationRejected("Invalid phone number or password.")
    valid = verify_password(user.password_hash, password)
    if not valid or user.status != "active" or user.phone_verified_at is None:
        record_event(
            session,
            "auth.login.failed",
            subject_user_id=user.id,
            details={"reason": "invalid_credentials", **audit_context},
        )
        session.commit()
        raise AuthenticationRejected("Invalid phone number or password.")
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    if user.global_role is not None and user.global_role.key == "admin":
        try:
            return LoginResult(
                challenge=create_admin_login_challenge(session, user.id),
                requires_password_change=user.password_change_required,
            )
        except MfaLoginRateLimited:
            raise
        except MfaLoginRejected:
            try:
                return LoginResult(
                    challenge=create_admin_enrollment_login_challenge(session, user.id),
                    requires_password_change=user.password_change_required,
                )
            except MfaLoginRateLimited:
                raise
            except MfaLoginRejected as exc:
                record_event(
                    session,
                    "auth.mfa.login.unavailable",
                    subject_user_id=user.id,
                    details={"reason": "mfa_enrollment_unavailable"},
                )
                session.commit()
                raise AuthenticationRejected(
                    "Administrator MFA is unavailable."
                ) from exc
    refresh_session, refresh_token = create_session_and_refresh(session, user)
    access_token, expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    record_event(
        session,
        "auth.login.succeeded",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"session_id": str(refresh_session.id), **audit_context},
    )
    return LoginResult(
        pair=TokenPair(access_token, refresh_token, expires_at, refresh_session.id),
        requires_password_change=user.password_change_required,
    )



def login_with_username(
    session: Session,
    username: str,
    password: str,
    settings: AuthSettings,
    *,
    client_ip: str | None = None,
    user_agent: str | None = None,
) -> LoginResult:
    """Courier login by admin-created username. No self-registration, no OTP.

    Only active users whose global role is ``courier`` may use this path.
    Admins still go through MFA on the phone path; staff/admin accounts
    created here keep their existing phone+password (plus MFA for admins).
    """
    name = (username or "").strip().lower()
    # Reuse the same throttle key space with a namespaced key so username
    # attempts do not lock the phone path (and vice versa).
    throttle_key = f"username:{name}"
    enforce_login_rate_limit(
        session, phone_e164=throttle_key, settings=settings, client_ip=client_ip
    )
    audit_context = login_audit_details(
        throttle_key, settings, client_ip=client_ip, user_agent=user_agent
    )
    from sqlalchemy import func as _func

    user = session.scalar(
        select(User).where(_func.lower(User.username) == name).with_for_update()
    )
    if user is None:
        verify_password(_dummy_password_hash(), password)
        record_event(
            session,
            "auth.courier_login.failed",
            details={"reason": "invalid_credentials", **audit_context},
        )
        session.commit()
        raise AuthenticationRejected("Invalid username or password.")
    role_key = user.global_role.key if user.global_role is not None else None
    valid = verify_password(user.password_hash, password)
    # Admin-created staff are phone-verified at creation. A username alone is
    # not enough for privileged roles other than courier.
    has_verified = user.phone_verified_at is not None or (
        role_key == "courier" and user.status == "active"
    )
    if not valid or user.status != "active" or role_key != "courier" or not has_verified:
        record_event(
            session,
            "auth.courier_login.failed",
            subject_user_id=user.id,
            details={"reason": "invalid_credentials", **audit_context},
        )
        session.commit()
        raise AuthenticationRejected("Invalid username or password.")
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    refresh_session, refresh_token = create_session_and_refresh(session, user)
    access_token, expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    record_event(
        session,
        "auth.courier_login.succeeded",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"session_id": str(refresh_session.id), **audit_context},
    )
    return LoginResult(
        pair=TokenPair(access_token, refresh_token, expires_at, refresh_session.id),
        requires_password_change=user.password_change_required,
    )


def verify_admin_mfa(
    session: Session, challenge_token: str, code: str, settings: AuthSettings
) -> LoginResult:
    from app.services.tokens import decode_access_token

    result: MfaSessionTokens = verify_admin_login_challenge(
        session, challenge_token, code, settings
    )
    claims = decode_access_token(result.access_token, settings)
    user_id = uuid.UUID(claims["sub"])
    user = session.get(User, user_id)
    return LoginResult(
        pair=TokenPair(
            result.access_token, result.refresh_token, result.expires_at, result.session_id
        ),
        requires_password_change=user.password_change_required if user else False,
    )


def refresh(session: Session, refresh_token: str, settings: AuthSettings) -> TokenPair:
    access, replacement, expires_at = rotate_refresh_token(
        session, refresh_token, settings
    )
    # The replacement session id is read from the signed access token claim.
    from app.services.tokens import decode_access_token

    claims = decode_access_token(access, settings)
    return TokenPair(access, replacement, expires_at, uuid.UUID(claims["sid"]))


def reset_password(
    session: Session,
    phone: str,
    code: str,
    new_password: str,
    settings: AuthSettings,
) -> None:
    phone_e164 = normalize_phone(phone)
    user = session.scalar(
        select(User).where(User.phone_e164 == phone_e164).with_for_update()
    )
    if user is None or user.status != "active" or user.phone_verified_at is None:
        raise AuthenticationRejected("Password reset is unavailable.")
    verify_otp(
        session,
        phone_e164,
        "password_reset",
        code,
        settings,
        user_id=user.id,
    )
    user.password_hash = hash_password(new_password)
    revoked = revoke_all_sessions(session, user.id, "password_reset")
    record_event(
        session,
        "auth.password.reset",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"sessions_revoked": revoked},
    )


def recover_single_admin_password(
    session: Session,
    *,
    username: str,
    new_password: str,
) -> User:
    """Emergency CLI-only admin password recovery for sofra_test.

    Resets an administrator's password by username, revokes all sessions,
    and preserves MFA enrollment. Requires SOFRA_ADMIN_RECOVERY=1 and a
    TEST_DATABASE_URL targeting sofra_test.
    """
    import os

    if os.getenv("SOFRA_ADMIN_RECOVERY") != "1":
        raise AuthenticationRejected("Emergency admin recovery is disabled.")
    from app.core.config import get_database_url

    database_url = get_database_url()
    if database_url.database != "sofra_test":
        raise AuthenticationRejected(
            "Emergency admin recovery is limited to 'sofra_test'."
        )

    name = (username or "").strip().lower()
    target = session.scalar(
        select(User).where(func.lower(User.username) == name).with_for_update()
    )
    if target is None or target.role_id is None:
        raise AuthenticationRejected("Target administrator not found.")
    from app.models.identity import Role

    role = session.get(Role, target.role_id)
    if role is None or role.key != "admin":
        raise AuthenticationRejected("Target is not an administrator.")
    if target.status != "active":
        raise AuthenticationRejected("Target administrator is not active.")

    target.password_hash = hash_password(new_password)
    revoked = revoke_all_sessions(session, target.id, "admin_emergency_password_recovery")
    record_event(
        session,
        "auth.admin.emergency_password_recovery",
        subject_user_id=target.id,
        details={"sessions_revoked": revoked},
    )
    return target
