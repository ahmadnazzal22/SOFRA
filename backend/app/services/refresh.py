from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import RefreshSession, RefreshTokenHistory
from app.models.identity import User
from app.services.audit import record_event
from app.services.tokens import (
    create_access_token,
    create_refresh_token,
    hash_refresh_token,
)


class RefreshRejected(ValueError):
    pass


class RefreshReuseDetected(RefreshRejected):
    pass


def rotate_refresh_token(
    session: Session, raw_token: str, settings: AuthSettings
) -> tuple[str, str, int]:
    token_hash = hash_refresh_token(raw_token)
    token_ref = session.scalar(
        select(RefreshTokenHistory).where(RefreshTokenHistory.token_hash == token_hash)
    )
    if token_ref is None:
        raise RefreshRejected("Refresh token is invalid.")
    session_ref = session.scalar(
        select(RefreshSession).where(RefreshSession.id == token_ref.refresh_session_id)
    )
    if session_ref is None:
        raise RefreshRejected("Refresh token is invalid.")
    user = session.scalar(
        select(User).where(User.id == session_ref.user_id).with_for_update()
    )
    refresh_session = session.scalar(
        select(RefreshSession)
        .where(RefreshSession.id == session_ref.id)
        .with_for_update()
    )
    current = session.scalar(
        select(RefreshTokenHistory)
        .where(RefreshTokenHistory.id == token_ref.id)
        .with_for_update()
    )
    if current is None or refresh_session is None:
        raise RefreshRejected("Refresh token is invalid.")
    if current.consumed_at is not None:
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
        raise RefreshReuseDetected("Refresh token reuse detected; session revoked.")
    if refresh_session.revoked_at is not None:
        raise RefreshRejected("Refresh session is revoked.")

    if user is None or user.status != "active" or user.phone_verified_at is None:
        refresh_session.revoked_at = datetime.now(timezone.utc)
        refresh_session.revoke_reason = "account_unavailable"
        session.commit()
        raise RefreshRejected("Account is unavailable.")

    instant = datetime.now(timezone.utc)
    replacement = create_refresh_token()
    replacement_hash = hash_refresh_token(replacement)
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
