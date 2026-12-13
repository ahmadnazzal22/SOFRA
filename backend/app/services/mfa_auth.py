from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import (
    AdminMfaCredential,
    AdminMfaEnrollmentRequest,
    AdminMfaLoginChallenge,
)
from app.models.identity import User
from app.services.audit import record_event
from app.services.mfa import MfaCryptoError, decrypt_totp_secret, verify_totp
from app.services.sessions import create_session_and_refresh
from app.services.tokens import create_access_token

CHALLENGE_TTL = timedelta(minutes=5)
CHALLENGE_WINDOW = timedelta(minutes=10)
MAX_CHALLENGES_PER_WINDOW = 5
MAX_FAILED_ATTEMPTS = 5
LOCKOUT_DURATION = timedelta(minutes=15)


class MfaLoginRejected(ValueError):
    pass


class MfaConfigurationError(RuntimeError):
    pass


class MfaLoginRateLimited(ValueError):
    def __init__(self, retry_after_seconds: int) -> None:
        self.retry_after_seconds = retry_after_seconds
        super().__init__("MFA verification is temporarily unavailable.")


@dataclass(frozen=True)
class MfaLoginChallenge:
    token: str
    expires_in: int = int(CHALLENGE_TTL.total_seconds())


@dataclass(frozen=True)
class MfaSessionTokens:
    access_token: str
    refresh_token: str
    expires_at: int
    session_id: uuid.UUID


def _hash_challenge(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_admin_login_challenge(
    session: Session, user_id: uuid.UUID
) -> MfaLoginChallenge:
    instant = datetime.now(timezone.utc)
    credential = session.scalar(
        select(AdminMfaCredential)
        .where(AdminMfaCredential.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if credential is None:
        raise MfaLoginRejected("Administrator MFA is not enrolled.")
    if credential.blocked_until is not None and credential.blocked_until > instant:
        raise MfaLoginRateLimited(
            max(1, int((credential.blocked_until - instant).total_seconds()))
        )
    if credential.blocked_until is not None:
        credential.blocked_until = None
        credential.failed_attempts = 0
    recent = session.scalar(
        select(func.count())
        .select_from(AdminMfaLoginChallenge)
        .where(
            AdminMfaLoginChallenge.user_id == user_id,
            AdminMfaLoginChallenge.created_at >= instant - CHALLENGE_WINDOW,
        )
    )
    if recent is not None and recent >= MAX_CHALLENGES_PER_WINDOW:
        raise MfaLoginRateLimited(int(CHALLENGE_WINDOW.total_seconds()))
    token = secrets.token_urlsafe(32)
    session.add(
        AdminMfaLoginChallenge(
            user_id=user_id,
            token_hash=_hash_challenge(token),
            purpose="login",
            expires_at=instant + CHALLENGE_TTL,
        )
    )
    record_event(
        session,
        "auth.mfa.challenge.created",
        subject_user_id=user_id,
        details={"expires_in_seconds": int(CHALLENGE_TTL.total_seconds())},
    )
    session.flush()
    return MfaLoginChallenge(token)


def create_admin_enrollment_login_challenge(
    session: Session, user_id: uuid.UUID
) -> MfaLoginChallenge:
    instant = datetime.now(timezone.utc)
    request = session.scalar(
        select(AdminMfaEnrollmentRequest)
        .where(
            AdminMfaEnrollmentRequest.user_id == user_id,
            AdminMfaEnrollmentRequest.approved_at.is_not(None),
            AdminMfaEnrollmentRequest.rejected_at.is_(None),
            AdminMfaEnrollmentRequest.activated_at.is_(None),
            AdminMfaEnrollmentRequest.expires_at > instant,
            AdminMfaEnrollmentRequest.replaces_existing.is_(False),
            AdminMfaEnrollmentRequest.failed_attempts < MAX_FAILED_ATTEMPTS,
        )
        .order_by(AdminMfaEnrollmentRequest.requested_at.desc())
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if request is None:
        raise MfaLoginRejected("Approved MFA enrollment is unavailable.")
    recent = session.scalar(
        select(func.count())
        .select_from(AdminMfaLoginChallenge)
        .where(
            AdminMfaLoginChallenge.user_id == user_id,
            AdminMfaLoginChallenge.created_at >= instant - CHALLENGE_WINDOW,
        )
    )
    if recent is not None and recent >= MAX_CHALLENGES_PER_WINDOW:
        raise MfaLoginRateLimited(int(CHALLENGE_WINDOW.total_seconds()))
    token = secrets.token_urlsafe(32)
    session.add(
        AdminMfaLoginChallenge(
            user_id=user_id,
            token_hash=_hash_challenge(token),
            purpose="enrollment",
            enrollment_request_id=request.id,
            expires_at=min(request.expires_at, instant + CHALLENGE_TTL),
        )
    )
    record_event(
        session,
        "auth.mfa.enrollment.challenge_created",
        subject_user_id=user_id,
        details={"request_id": str(request.id)},
    )
    session.flush()
    return MfaLoginChallenge(token)


def verify_admin_login_challenge(
    session: Session,
    challenge_token: str,
    code: str,
    settings: AuthSettings,
) -> MfaSessionTokens:
    if settings.mfa_encryption_key is None:
        raise MfaConfigurationError("The MFA encryption key is not configured.")
    challenge = session.scalar(
        select(AdminMfaLoginChallenge)
        .where(
            AdminMfaLoginChallenge.token_hash == _hash_challenge(challenge_token),
            AdminMfaLoginChallenge.purpose.in_(("login", "enrollment")),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    instant = datetime.now(timezone.utc)
    if (
        challenge is None
        or challenge.consumed_at is not None
        or challenge.expires_at <= instant
        or (challenge.blocked_until is not None and challenge.blocked_until > instant)
    ):
        raise MfaLoginRejected("MFA verification failed.")
    user = session.scalar(
        select(User)
        .where(User.id == challenge.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if (
        user is None
        or user.status != "active"
        or user.phone_verified_at is None
        or user.global_role is None
        or user.global_role.key != "admin"
    ):
        raise MfaLoginRejected("MFA verification failed.")
    credential = session.scalar(
        select(AdminMfaCredential)
        .where(AdminMfaCredential.user_id == challenge.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    request = None
    if challenge.purpose == "login":
        if credential is None or (
            credential.blocked_until is not None and credential.blocked_until > instant
        ):
            raise MfaLoginRejected("MFA verification failed.")
        encrypted_secret = credential.encrypted_secret
        last_counter = credential.last_used_counter
    else:
        if credential is not None or challenge.enrollment_request_id is None:
            raise MfaLoginRejected("MFA verification failed.")
        request = session.scalar(
            select(AdminMfaEnrollmentRequest)
            .where(
                AdminMfaEnrollmentRequest.id == challenge.enrollment_request_id,
                AdminMfaEnrollmentRequest.user_id == user.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if (
            request is None
            or request.replaces_existing
            or request.approved_at is None
            or request.rejected_at is not None
            or request.activated_at is not None
            or request.expires_at <= instant
            or request.failed_attempts >= MAX_FAILED_ATTEMPTS
        ):
            raise MfaLoginRejected("MFA verification failed.")
        encrypted_secret = request.encrypted_secret
        last_counter = request.last_used_counter
    try:
        secret = decrypt_totp_secret(encrypted_secret, settings.mfa_encryption_key)
    except MfaCryptoError as exc:
        raise MfaConfigurationError("The MFA credential cannot be decrypted.") from exc
    counter = verify_totp(secret, code, last_counter=last_counter)
    if counter is None:
        challenge.failed_attempts += 1
        is_blocked = challenge.failed_attempts >= MAX_FAILED_ATTEMPTS
        if is_blocked:
            challenge.blocked_until = instant + LOCKOUT_DURATION
        if credential is not None:
            credential.failed_attempts += 1
            if credential.failed_attempts >= MAX_FAILED_ATTEMPTS:
                credential.blocked_until = instant + LOCKOUT_DURATION
                is_blocked = True
        if request is not None:
            request.failed_attempts += 1
            is_blocked = is_blocked or request.failed_attempts >= MAX_FAILED_ATTEMPTS
        record_event(
            session,
            "auth.mfa.login.failed",
            subject_user_id=user.id,
            details={"failed_attempts": challenge.failed_attempts},
        )
        session.commit()
        if is_blocked:
            raise MfaLoginRateLimited(int(LOCKOUT_DURATION.total_seconds()))
        raise MfaLoginRejected("MFA verification failed.")
    challenge.consumed_at = instant
    if request is not None:
        request.last_used_counter = counter
        request.activated_at = instant
        session.add(
            AdminMfaCredential(
                user_id=user.id,
                encrypted_secret=request.encrypted_secret,
                last_used_counter=counter,
            )
        )
        record_event(
            session,
            "auth.mfa.enrollment.activated",
            actor_user_id=user.id,
            subject_user_id=user.id,
            details={"request_id": str(request.id)},
        )
    else:
        credential.last_used_counter = counter
        credential.failed_attempts = 0
        credential.blocked_until = None
        record_event(
            session,
            "auth.mfa.login.succeeded",
            actor_user_id=user.id,
            subject_user_id=user.id,
            details={},
        )
    refresh_session, refresh_token = create_session_and_refresh(
        session, user, mfa_verified=True
    )
    access_token, expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    session.flush()
    return MfaSessionTokens(access_token, refresh_token, expires_at, refresh_session.id)
