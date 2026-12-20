from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import AdminMfaCredential, AdminMfaEnrollmentRequest
from app.models.identity import Role, User
from app.services.audit import record_event
from app.services.mfa import (
    MfaCryptoError,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    provisioning_uri,
    verify_totp,
)
from app.services.mfa_auth import MfaConfigurationError, MfaSessionTokens
from app.services.sessions import create_session_and_refresh, revoke_all_sessions
from app.services.tokens import create_access_token

ENROLLMENT_TTL = timedelta(minutes=30)
MAX_ENROLLMENT_ATTEMPTS = 5


class MfaEnrollmentRejected(ValueError):
    pass


@dataclass(frozen=True)
class MfaEnrollmentSetup:
    request_id: uuid.UUID
    provisioning_uri: str
    expires_at: datetime


def _active_admin(session: Session, user_id: uuid.UUID) -> User | None:
    return session.scalar(
        select(User)
        .join(Role, Role.id == User.role_id)
        .where(
            User.id == user_id,
            User.status == "active",
            User.phone_verified_at.is_not(None),
            Role.key == "admin",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def request_admin_mfa_enrollment(
    session: Session,
    target_user_id: uuid.UUID,
    requester_user_id: uuid.UUID,
    settings: AuthSettings,
    *,
    replaces_existing: bool = False,
) -> MfaEnrollmentSetup:
    key = settings.mfa_encryption_key
    if key is None:
        raise MfaConfigurationError("The MFA encryption key is not configured.")
    requester = _active_admin(session, requester_user_id)
    target = _active_admin(session, target_user_id)
    requester_credential = session.scalar(
        select(AdminMfaCredential).where(
            AdminMfaCredential.user_id == requester_user_id
        )
    )
    if requester is None or requester_credential is None or target is None:
        raise MfaEnrollmentRejected("MFA enrollment is unavailable.")
    if requester_user_id == target_user_id:
        raise MfaEnrollmentRejected("Self-approval is not permitted.")
    existing_credential = session.scalar(
        select(AdminMfaCredential).where(AdminMfaCredential.user_id == target_user_id)
    )
    if replaces_existing != (existing_credential is not None):
        raise MfaEnrollmentRejected("MFA enrollment state does not match the request.")
    instant = datetime.now(timezone.utc)
    active_request = session.scalar(
        select(AdminMfaEnrollmentRequest.id)
        .where(
            AdminMfaEnrollmentRequest.user_id == target_user_id,
            AdminMfaEnrollmentRequest.expires_at > instant,
            AdminMfaEnrollmentRequest.rejected_at.is_(None),
            AdminMfaEnrollmentRequest.activated_at.is_(None),
        )
        .limit(1)
    )
    if active_request is not None:
        raise MfaEnrollmentRejected("An MFA enrollment request is already active.")
    secret = generate_totp_secret()
    request = AdminMfaEnrollmentRequest(
        user_id=target_user_id,
        requested_by_user_id=requester_user_id,
        encrypted_secret=encrypt_totp_secret(secret, key),
        replaces_existing=replaces_existing,
        expires_at=instant + ENROLLMENT_TTL,
    )
    session.add(request)
    session.flush()
    record_event(
        session,
        "auth.mfa.enrollment.requested",
        actor_user_id=requester_user_id,
        subject_user_id=target_user_id,
        details={
            "request_id": str(request.id),
            "replaces_existing": replaces_existing,
        },
    )
    return MfaEnrollmentSetup(
        request.id,
        provisioning_uri(secret, target.phone_e164),
        request.expires_at,
    )


def decide_admin_mfa_enrollment(
    session: Session,
    request_id: uuid.UUID,
    approver_user_id: uuid.UUID,
    *,
    approve: bool,
) -> None:
    approver = _active_admin(session, approver_user_id)
    approver_credential = session.scalar(
        select(AdminMfaCredential).where(AdminMfaCredential.user_id == approver_user_id)
    )
    request = session.scalar(
        select(AdminMfaEnrollmentRequest)
        .where(AdminMfaEnrollmentRequest.id == request_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    instant = datetime.now(timezone.utc)
    if (
        approver is None
        or approver_credential is None
        or request is None
        or request.expires_at <= instant
        or request.approved_at is not None
        or request.rejected_at is not None
        or request.activated_at is not None
        or approver_user_id in {request.user_id, request.requested_by_user_id}
    ):
        raise MfaEnrollmentRejected("MFA enrollment decision is unavailable.")
    if approve:
        request.approved_by_user_id = approver_user_id
        request.approved_at = instant
        event_type = "auth.mfa.enrollment.approved"
    else:
        request.rejected_by_user_id = approver_user_id
        request.rejected_at = instant
        event_type = "auth.mfa.enrollment.rejected"
    record_event(
        session,
        event_type,
        actor_user_id=approver_user_id,
        subject_user_id=request.user_id,
        details={"request_id": str(request.id)},
    )


def activate_admin_mfa_replacement(
    session: Session,
    request_id: uuid.UUID,
    user: User,
    code: str,
    settings: AuthSettings,
) -> MfaSessionTokens:
    key = settings.mfa_encryption_key
    if key is None:
        raise MfaConfigurationError("The MFA encryption key is not configured.")
    request = session.scalar(
        select(AdminMfaEnrollmentRequest)
        .where(
            AdminMfaEnrollmentRequest.id == request_id,
            AdminMfaEnrollmentRequest.user_id == user.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    credential = session.scalar(
        select(AdminMfaCredential)
        .where(AdminMfaCredential.user_id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    instant = datetime.now(timezone.utc)
    if (
        request is None
        or credential is None
        or not request.replaces_existing
        or request.approved_at is None
        or request.rejected_at is not None
        or request.activated_at is not None
        or request.expires_at <= instant
        or request.failed_attempts >= MAX_ENROLLMENT_ATTEMPTS
    ):
        raise MfaEnrollmentRejected("MFA replacement is unavailable.")
    try:
        secret = decrypt_totp_secret(request.encrypted_secret, key)
    except MfaCryptoError as exc:
        raise MfaConfigurationError("The MFA enrollment cannot be decrypted.") from exc
    counter = verify_totp(secret, code, last_counter=request.last_used_counter)
    if counter is None:
        request.failed_attempts += 1
        record_event(
            session,
            "auth.mfa.replacement.failed",
            subject_user_id=user.id,
            details={
                "request_id": str(request.id),
                "failed_attempts": request.failed_attempts,
            },
        )
        session.commit()
        raise MfaEnrollmentRejected("MFA replacement verification failed.")
    request.last_used_counter = counter
    request.activated_at = instant
    credential.encrypted_secret = request.encrypted_secret
    credential.last_used_counter = counter
    credential.failed_attempts = 0
    credential.blocked_until = None
    revoke_all_sessions(session, user.id, "mfa_replaced")
    refresh_session, refresh_token = create_session_and_refresh(
        session, user, reason="mfa_replaced", mfa_verified=True
    )
    access_token, expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    record_event(
        session,
        "auth.mfa.replacement.completed",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"request_id": str(request.id), "session_id": str(refresh_session.id)},
    )
    session.flush()
    return MfaSessionTokens(access_token, refresh_token, expires_at, refresh_session.id)
