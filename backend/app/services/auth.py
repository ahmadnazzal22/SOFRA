from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import PhoneVerificationCode
from app.models.identity import Role, User
from app.services.audit import record_event
from app.services.mfa import (
    InvalidMfaToken,
    create_login_challenge,
    is_mfa_enrolled,
    verify_login_challenge,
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
class TokenPair:
    access_token: str
    refresh_token: str
    expires_at: int
    session_id: uuid.UUID


@dataclass(frozen=True)
class StaffLoginResult:
    kind: Literal["tokens", "mfa_required"]
    pair: TokenPair | None = None
    challenge_id: uuid.UUID | None = None
    challenge_token: str | None = None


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
    record = session.get(PhoneVerificationCode, record_id, with_for_update=True)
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
) -> TokenPair:
    phone_e164 = normalize_phone(phone)
    user = session.scalar(
        select(User).where(User.phone_e164 == phone_e164).with_for_update()
    )
    if user is None:
        verify_password(_dummy_password_hash(), password)
        record_event(
            session, "auth.login.failed", details={"reason": "invalid_credentials"}
        )
        session.commit()
        raise AuthenticationRejected("Invalid phone number or password.")
    valid = verify_password(user.password_hash, password)
    if (
        not valid
        or user.status != "active"
        or user.phone_verified_at is None
        or user.global_role is None
        or user.global_role.key != "customer"
    ):
        record_event(
            session,
            "auth.login.failed",
            subject_user_id=user.id,
            details={"reason": "invalid_credentials"},
        )
        session.commit()
        raise AuthenticationRejected("Invalid phone number or password.")
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    refresh_session, refresh_token = create_session_and_refresh(session, user)
    access_token, expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    record_event(
        session,
        "auth.login.succeeded",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"session_id": str(refresh_session.id)},
    )
    return TokenPair(access_token, refresh_token, expires_at, refresh_session.id)


def _authenticate_staff(
    session: Session, username: str, password: str, settings: AuthSettings
) -> User:
    login_key = username.strip().lower()
    dummy = _dummy_password_hash()
    user = session.scalar(
        select(User)
        .where(func.lower(User.username) == login_key, User.username.is_not(None))
        .with_for_update()
    )
    if user is None:
        verify_password(dummy, password)
        record_event(
            session,
            "auth.staff.login.failed",
            details={"reason": "invalid_credentials"},
        )
        session.commit()
        raise AuthenticationRejected("Invalid username or password.")
    valid = verify_password(user.password_hash, password)
    if not valid or user.status != "active":
        record_event(
            session,
            "auth.staff.login.failed",
            subject_user_id=user.id,
            details={"reason": "invalid_credentials"},
        )
        session.commit()
        raise AuthenticationRejected("Invalid username or password.")
    return user


def login_staff(
    session: Session,
    username: str,
    password: str,
    settings: AuthSettings,
) -> StaffLoginResult:
    user = _authenticate_staff(session, username, password, settings)
    if user.global_role is not None and user.global_role.key == "admin":
        if is_mfa_enrolled(session, user.id):
            challenge, raw_token = create_login_challenge(
                session, user_id=user.id, purpose="login"
            )
            return StaffLoginResult(
                kind="mfa_required",
                challenge_id=challenge.id,
                challenge_token=raw_token,
            )
    refresh_session, refresh_token = create_session_and_refresh(session, user)
    access_token, expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    record_event(
        session,
        "auth.staff.login.succeeded",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"session_id": str(refresh_session.id)},
    )
    return StaffLoginResult(kind="tokens", pair=TokenPair(
        access_token, refresh_token, expires_at, refresh_session.id
    ))


def verify_staff_mfa(
    session: Session,
    challenge_id: uuid.UUID,
    token: str,
    settings: AuthSettings,
) -> TokenPair:
    challenge = verify_login_challenge(session, challenge_id=challenge_id, token=token)
    user = session.get(User, challenge.user_id)
    if user is None or user.status != "active":
        raise InvalidMfaToken("The account is unavailable.")
    refresh_session, refresh_token = create_session_and_refresh(session, user)
    access_token, expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    record_event(
        session,
        "auth.staff.mfa.login.succeeded",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"session_id": str(refresh_session.id)},
    )
    return TokenPair(access_token, refresh_token, expires_at, refresh_session.id)


def _ensure_base_roles(session: Session) -> dict[str, Role]:
    roles: dict[str, Role] = {}
    for key, name in (
        ("customer", "Customer"),
        ("courier", "Courier"),
        ("admin", "Administrator"),
        ("staff", "Staff"),
    ):
        role = session.scalar(select(Role).where(Role.key == key))
        if role is None:
            role = Role(key=key, name=name)
            session.add(role)
            session.flush()
        roles[key] = role
    return roles


def create_initial_admin(
    session: Session,
    username: str,
    email: str,
    password: str,
) -> User:
    roles = _ensure_base_roles(session)
    admin_role = roles["admin"]
    existing_admin = session.scalar(
        select(User).join(Role, Role.id == User.role_id).where(Role.key == "admin")
    )
    if existing_admin is not None:
        raise ValueError("Initial provisioning is closed: an administrator exists.")
    login_key = username.strip().lower()
    if not login_key:
        raise ValueError("Username is required.")
    email_key = email.strip().lower()
    if not email_key:
        raise ValueError("Email is required.")
    if session.scalar(select(User.id).where(func.lower(User.username) == login_key)):
        raise ValueError("Username is already taken.")
    if session.scalar(select(User.id).where(func.lower(User.email) == email_key)):
        raise ValueError("Email is already taken.")
    try:
        password_hash = hash_password(password)
    except ValueError as exc:
        raise ValueError("Invalid password.") from exc
    user = User(
        username=login_key,
        email=email_key,
        password_hash=password_hash,
        role_id=admin_role.id,
        status="active",
    )
    session.add(user)
    session.flush()
    record_event(
        session,
        "auth.admin.initial_provisioned",
        subject_user_id=user.id,
        details={"username": login_key},
    )
    return user


def reset_admin_password(
    session: Session,
    *,
    actor_user_id: uuid.UUID,
    target_user_id: uuid.UUID,
    new_password: str,
) -> User:
    actor = session.get(User, actor_user_id)
    if actor is None or actor.status != "active":
        raise AuthenticationRejected("Unauthorized.")
    actor_role = session.get(Role, actor.role_id) if actor.role_id else None
    if actor_role is None or actor_role.key != "admin":
        raise AuthenticationRejected("Only an administrator can reset credentials.")
    target = session.get(User, target_user_id)
    if target is None or target.status != "active":
        raise AuthenticationRejected("Target account not found.")
    target_role = session.get(Role, target.role_id) if target.role_id else None
    if target_role is None or target_role.key != "admin":
        raise AuthenticationRejected("Target is not an administrator.")
    if target_user_id == actor_user_id:
        raise AuthenticationRejected(
            "Use the staff login flow to change your own password."
        )
    try:
        password_hash = hash_password(new_password)
    except ValueError as exc:
        raise ValueError("Invalid password.") from exc
    target.password_hash = password_hash
    revoked = revoke_all_sessions(session, target_user_id, "admin_password_reset")
    session.flush()
    record_event(
        session,
        "auth.admin.password.reset",
        actor_user_id=actor_user_id,
        subject_user_id=target_user_id,
        details={"sessions_revoked": revoked},
    )
    return target


def recover_single_admin_password(
    session: Session,
    *,
    username: str,
    new_password: str,
) -> User:
    if os.getenv("SOFRA_EMERGENCY_ADMIN_RECOVERY") != "1":
        raise AuthenticationRejected("Emergency admin recovery is disabled.")
    database_url = os.getenv("TEST_DATABASE_URL", "")
    if "sofra_test" not in database_url:
        raise AuthenticationRejected(
            "Emergency admin recovery is limited to 'sofra_test'."
        )

    login_key = username.strip().lower()
    target = session.scalar(
        select(User)
        .join(Role, Role.id == User.role_id)
        .where(func.lower(User.username) == login_key, Role.key == "admin")
    )
    if target is None:
        raise AuthenticationRejected("Target administrator not found.")
    if target.status != "active":
        raise AuthenticationRejected("Target administrator is not active.")

    try:
        password_hash = hash_password(new_password)
    except ValueError as exc:
        raise ValueError("Invalid password.") from exc
    target.password_hash = password_hash
    revoked = revoke_all_sessions(
        session, target.id, "admin_emergency_password_recovery"
    )
    session.flush()
    record_event(
        session,
        "auth.admin.emergency_password_recovery",
        subject_user_id=target.id,
        details={"sessions_revoked": revoked},
    )
    return target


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
