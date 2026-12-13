from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.authentication import RefreshSession, RefreshTokenHistory
from app.models.identity import User
from app.services.audit import record_event
from app.services.tokens import create_refresh_token, hash_refresh_token


def create_session_and_refresh(
    session: Session,
    user: User,
    *,
    reason: str = "new_login",
    mfa_verified: bool = False,
) -> tuple[RefreshSession, str]:
    locked_user = session.scalar(
        select(User).where(User.id == user.id).with_for_update()
    )
    if locked_user is None or locked_user.status != "active":
        raise ValueError("Account is unavailable.")
    instant = datetime.now(timezone.utc)
    session.execute(
        update(RefreshSession)
        .where(
            RefreshSession.user_id == user.id,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=instant, revoke_reason=reason)
    )
    refresh_session = RefreshSession(user_id=user.id, mfa_verified=mfa_verified)
    session.add(refresh_session)
    session.flush()
    raw_token = create_refresh_token()
    session.add(
        RefreshTokenHistory(
            refresh_session_id=refresh_session.id,
            token_hash=hash_refresh_token(raw_token),
        )
    )
    record_event(
        session,
        "auth.session.created",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"reason": reason},
    )
    session.flush()
    return refresh_session, raw_token


def revoke_session(
    session: Session, session_id: uuid.UUID, reason: str, actor_id: uuid.UUID
) -> bool:
    # ``populate_existing`` matters here: the session row may already be
    # loaded in this request's identity map (e.g. via get_current_user), and a
    # locked re-select would otherwise return that stale copy, hiding a
    # concurrent revocation and producing a second revoke + audit event.
    refresh_session = session.scalar(
        select(RefreshSession)
        .where(RefreshSession.id == session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if refresh_session is None or refresh_session.revoked_at is not None:
        return False
    refresh_session.revoked_at = datetime.now(timezone.utc)
    refresh_session.revoke_reason = reason
    record_event(
        session,
        "auth.session.revoked",
        actor_user_id=actor_id,
        subject_user_id=refresh_session.user_id,
        details={"reason": reason},
    )
    return True


def revoke_session_by_refresh_token(
    session: Session, raw_token: str, reason: str = "logout"
) -> bool:
    """Revoke the session that owns ``raw_token`` (M11-4).

    Allows a client to log out after its 120-second access token expired: the
    presented refresh token is looked up by hash (never by plaintext), and only
    that session is revoked. Possession of a refresh token already authorises
    full use of the session, so this grants no new capability.
    """
    token_ref = session.scalar(
        select(RefreshTokenHistory).where(
            RefreshTokenHistory.token_hash == hash_refresh_token(raw_token)
        )
    )
    if token_ref is None:
        return False
    refresh_session = session.scalar(
        select(RefreshSession)
        .where(RefreshSession.id == token_ref.refresh_session_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if refresh_session is None or refresh_session.revoked_at is not None:
        return False
    refresh_session.revoked_at = datetime.now(timezone.utc)
    refresh_session.revoke_reason = reason
    record_event(
        session,
        "auth.session.revoked",
        actor_user_id=refresh_session.user_id,
        subject_user_id=refresh_session.user_id,
        details={"reason": reason, "channel": "refresh_token"},
    )
    return True


def revoke_all_sessions(session: Session, user_id: uuid.UUID, reason: str) -> int:
    instant = datetime.now(timezone.utc)
    result = session.execute(
        update(RefreshSession)
        .where(
            RefreshSession.user_id == user_id,
            RefreshSession.revoked_at.is_(None),
        )
        .values(revoked_at=instant, revoke_reason=reason)
    )
    if result.rowcount:
        record_event(
            session,
            "auth.sessions.revoked_all",
            actor_user_id=user_id,
            subject_user_id=user_id,
            details={"reason": reason, "count": result.rowcount},
        )
    return result.rowcount or 0
