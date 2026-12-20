from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.authentication import (
    AdminMfaCredential,
    AdminMfaEnrollmentRequest,
    AdminMfaLoginChallenge,
)
from app.services.audit import record_event

_MFA_CODE_LENGTH = 6
_MFA_CHALLENGE_TTL_MINUTES = 10
_MFA_ENROLLMENT_TTL_HOURS = 24


class MfaError(ValueError):
    pass


class MfaNotEnrolled(MfaError):
    pass


class InvalidMfaToken(MfaError):
    pass


class MfaRateLimited(MfaError):
    pass


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def is_mfa_enrolled(session: Session, user_id: uuid.UUID) -> bool:
    return (
        session.scalar(
            select(AdminMfaCredential.user_id).where(
                AdminMfaCredential.user_id == user_id
            )
        )
        is not None
    )


def activate_mfa(
    session: Session,
    *,
    user_id: uuid.UUID,
    encrypted_secret: bytes,
    actor_user_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> AdminMfaCredential:
    instant = now or datetime.now(timezone.utc)
    credential = session.scalar(
        select(AdminMfaCredential).where(AdminMfaCredential.user_id == user_id)
    )
    if credential is not None:
        raise MfaError("MFA is already enrolled for this user.")
    credential = AdminMfaCredential(
        user_id=user_id,
        encrypted_secret=encrypted_secret,
        enabled_at=instant,
    )
    session.add(credential)
    session.flush()
    record_event(
        session,
        "admin.mfa.activated",
        actor_user_id=actor_user_id or user_id,
        subject_user_id=user_id,
        details={"enabled_at": instant.isoformat()},
    )
    return credential


def create_enrollment_request(
    session: Session,
    *,
    user_id: uuid.UUID,
    requested_by_user_id: uuid.UUID,
    encrypted_secret: bytes,
    replaces_existing: bool = False,
    now: datetime | None = None,
) -> AdminMfaEnrollmentRequest:
    instant = now or datetime.now(timezone.utc)
    existing = session.scalar(
        select(AdminMfaEnrollmentRequest).where(
            AdminMfaEnrollmentRequest.user_id == user_id,
            AdminMfaEnrollmentRequest.activated_at.is_(None),
            AdminMfaEnrollmentRequest.expires_at > instant,
        )
    )
    if existing is not None:
        raise MfaError("An enrollment request is already pending.")
    request = AdminMfaEnrollmentRequest(
        user_id=user_id,
        requested_by_user_id=requested_by_user_id,
        encrypted_secret=encrypted_secret,
        replaces_existing=replaces_existing,
        requested_at=instant,
        expires_at=instant + timedelta(hours=_MFA_ENROLLMENT_TTL_HOURS),
    )
    session.add(request)
    session.flush()
    record_event(
        session,
        "admin.mfa.enrollment_requested",
        actor_user_id=requested_by_user_id,
        subject_user_id=user_id,
        details={"enrollment_request_id": str(request.id)},
    )
    return request


def approve_enrollment(
    session: Session,
    *,
    enrollment_request_id: uuid.UUID,
    approver_user_id: uuid.UUID,
    now: datetime | None = None,
) -> AdminMfaEnrollmentRequest:
    instant = now or datetime.now(timezone.utc)
    request = session.scalar(
        select(AdminMfaEnrollmentRequest).where(
            AdminMfaEnrollmentRequest.id == enrollment_request_id
        )
    )
    if request is None:
        raise MfaError("Enrollment request not found.")
    if request.activated_at is not None or request.approved_at is not None:
        raise MfaError("Enrollment request already decided.")
    if request.expires_at <= instant:
        raise MfaError("Enrollment request has expired.")
    request.approved_by_user_id = approver_user_id
    request.approved_at = instant
    request.activated_at = instant
    session.flush()
    record_event(
        session,
        "admin.mfa.enrollment_approved",
        actor_user_id=approver_user_id,
        subject_user_id=request.user_id,
        details={"enrollment_request_id": str(request.id)},
    )
    return request


def create_login_challenge(
    session: Session,
    *,
    user_id: uuid.UUID,
    purpose: Literal["login", "enrollment"] = "login",
    now: datetime | None = None,
) -> tuple[AdminMfaLoginChallenge, str]:
    instant = now or datetime.now(timezone.utc)
    challenge = AdminMfaLoginChallenge(
        user_id=user_id,
        token_hash=_hash_token(secrets.token_urlsafe(32)),
        purpose=purpose,
        created_at=instant,
        expires_at=instant + timedelta(minutes=_MFA_CHALLENGE_TTL_MINUTES),
    )
    session.add(challenge)
    session.flush()
    raw_token = secrets.token_urlsafe(32)
    # The stored hash must match the token delivered to the admin's second channel.
    challenge.token_hash = _hash_token(raw_token)
    session.flush()
    record_event(
        session,
        "admin.mfa.login_challenge_created",
        actor_user_id=user_id,
        subject_user_id=user_id,
        details={"challenge_id": str(challenge.id), "purpose": purpose},
    )
    return challenge, raw_token


def verify_login_challenge(
    session: Session,
    *,
    challenge_id: uuid.UUID,
    token: str,
    now: datetime | None = None,
) -> AdminMfaLoginChallenge:
    instant = now or datetime.now(timezone.utc)
    challenge = session.scalar(
        select(AdminMfaLoginChallenge)
        .where(
            AdminMfaLoginChallenge.id == challenge_id,
            AdminMfaLoginChallenge.consumed_at.is_(None),
            AdminMfaLoginChallenge.purpose == "login",
        )
        .with_for_update()
    )
    if challenge is None:
        raise InvalidMfaToken("The MFA challenge is invalid or expired.")
    if challenge.blocked_until is not None and challenge.blocked_until > instant:
        raise MfaRateLimited("MFA challenges are temporarily delayed.")
    if challenge.expires_at <= instant:
        raise InvalidMfaToken("The MFA challenge is invalid or expired.")
    valid = hmac.compare_digest(challenge.token_hash, _hash_token(token))
    if not valid:
        challenge.failed_attempts += 1
        backoff_seconds = min(2 ** min(challenge.failed_attempts, 10), 3600)
        challenge.blocked_until = instant + timedelta(seconds=backoff_seconds)
        session.flush()
        session.commit()
        raise InvalidMfaToken("The MFA token is invalid.")
    challenge.consumed_at = instant
    challenge.failed_attempts = 0
    challenge.blocked_until = None
    session.flush()
    record_event(
        session,
        "admin.mfa.login_challenge_verified",
        actor_user_id=challenge.user_id,
        subject_user_id=challenge.user_id,
        details={"challenge_id": str(challenge.id)},
    )
    return challenge
