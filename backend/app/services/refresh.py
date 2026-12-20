from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import (
    AdminMfaCredential,
    RefreshSession,
    RefreshTokenHistory,
)
from app.models.identity import User
from app.services.audit import record_event
from app.services.identity_verification import has_verified_identity
from app.services.refresh_rate_limit import enforce_session_rotation_budget
from app.services.tokens import (
    create_access_token,
    create_refresh_token,
    hash_refresh_token,
)


class RefreshRejected(ValueError):
    pass


class RefreshTokenUnknown(RefreshRejected):
    """The presented token is not a token we ever issued (or its session is gone).

    Kept distinct from the other rejections so the rate limiter only counts
    guessing/invalid submissions, never legitimate states such as "account
    suspended" or "session revoked".
    """


class RefreshReuseDetected(RefreshRejected):
    pass


def _revoke_session_for_reuse(
    session: Session, refresh_session: RefreshSession
) -> None:
    """Revoke ``refresh_session`` after refresh-token reuse and audit it once.

    Idempotent: the revocation and the audit event are only written when the
    session is still active, so concurrent reuse detections cannot double
    revoke or double audit. The commit is intentional (and matches the
    historical behaviour) so the revocation and its audit event survive even
    when the caller's request transaction is later rolled back.
    """
    if refresh_session.revoked_at is None:
        refresh_session.revoked_at = datetime.now(timezone.utc)
        refresh_session.revoke_reason = "refresh_token_reuse"
        record_event(
            session,
            "auth.refresh.reuse_detected",
            actor_user_id=refresh_session.user_id,
            subject_user_id=refresh_session.user_id,
            details={"session_id": str(refresh_session.id)},
        )
        session.commit()


def rotate_refresh_token(
    session: Session, raw_token: str, settings: AuthSettings
) -> tuple[str, str, int]:
    token_hash = hash_refresh_token(raw_token)
    token_ref = session.scalar(
        select(RefreshTokenHistory).where(RefreshTokenHistory.token_hash == token_hash)
    )
    if token_ref is None:
        raise RefreshTokenUnknown("Refresh token is invalid.")
    session_ref = session.scalar(
        select(RefreshSession).where(RefreshSession.id == token_ref.refresh_session_id)
    )
    if session_ref is None:
        raise RefreshTokenUnknown("Refresh token is invalid.")
    # Rate limiting never revokes: it raises before any row lock or mutation and
    # the session stays usable once the window frees up.
    enforce_session_rotation_budget(session, session_ref.id)
    # The unlocked reads above may already hold stale identity-map copies of
    # these rows. By default SQLAlchemy returns those cached objects instead
    # of refreshing them, so the locks below would be acquired without their
    # freshly read state ever reaching the ORM objects. ``populate_existing``
    # makes each locked SELECT overwrite the cached attributes, so a request
    # that waited on the lock sees the latest committed ``consumed_at`` /
    # ``revoked_at`` values rather than stale ones.
    user = session.scalar(
        select(User)
        .where(User.id == session_ref.user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    refresh_session = session.scalar(
        select(RefreshSession)
        .where(RefreshSession.id == session_ref.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    current = session.scalar(
        select(RefreshTokenHistory)
        .where(RefreshTokenHistory.id == token_ref.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if current is None or refresh_session is None:
        raise RefreshTokenUnknown("Refresh token is invalid.")
    if current.consumed_at is not None:
        _revoke_session_for_reuse(session, refresh_session)
        raise RefreshReuseDetected("Refresh token reuse detected; session revoked.")
    if refresh_session.revoked_at is not None:
        raise RefreshRejected("Refresh session is revoked.")

    if (
        user is not None
        and user.global_role is not None
        and user.global_role.key == "admin"
        and (
            not refresh_session.mfa_verified
            or session.scalar(
                select(AdminMfaCredential.user_id).where(
                    AdminMfaCredential.user_id == user.id
                )
            )
            is None
        )
    ):
        refresh_session.revoked_at = datetime.now(timezone.utc)
        refresh_session.revoke_reason = "mfa_required"
        session.commit()
        raise RefreshRejected("Administrative MFA is required.")

    if user is None or user.status != "active" or not has_verified_identity(user):
        refresh_session.revoked_at = datetime.now(timezone.utc)
        refresh_session.revoke_reason = "account_unavailable"
        session.commit()
        raise RefreshRejected("Account is unavailable.")

    instant = datetime.now(timezone.utc)
    replacement = create_refresh_token()
    replacement_hash = hash_refresh_token(replacement)
    # The savepoint bounds the rotation writes only: both the token update and
    # the replacement insert either commit together inside it or are rolled
    # back together, leaving everything the request committed before it (and
    # the caller's transaction) intact. It is defence in depth: with the
    # authoritative locked reads above, a concurrent rotation can no longer
    # reach this block, and only the unique current-token index violation is
    # handled here. Trigger/connection/unexpected failures are never caught.
    try:
        with session.begin_nested():
            current.consumed_at = instant
            current.replaced_by_token_hash = replacement_hash
            session.flush()
            session.add(
                RefreshTokenHistory(
                    refresh_session_id=refresh_session.id,
                    token_hash=replacement_hash,
                    issued_at=instant,
                )
            )
            session.flush()
    except IntegrityError:
        # Another request consumed this token first (unique current-token
        # index). The savepoint has already been rolled back; re-read the
        # token row under its lock and route to the reuse path instead of
        # surfacing a server error.
        fresh = session.scalar(
            select(RefreshTokenHistory)
            .where(RefreshTokenHistory.id == token_ref.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if fresh is not None and fresh.consumed_at is not None:
            _revoke_session_for_reuse(session, refresh_session)
            raise RefreshReuseDetected(
                "Refresh token reuse detected; session revoked."
            ) from None
        raise
    access_token, access_expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    record_event(
        session,
        "auth.refresh.rotated",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"session_id": str(refresh_session.id)},
    )
    session.flush()
    return access_token, replacement, access_expires_at
