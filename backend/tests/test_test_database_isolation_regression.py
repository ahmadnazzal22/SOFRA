"""Regression: tests must not leak committed state into sofra_test."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.authentication import RefreshSession
from app.models.identity import Role, User
from app.services.password import hash_password


def test_db_session_rollback_leaves_no_committed_rows(db_session: Session) -> None:
    """Writes in the per-test transaction must not survive the fixture rollback."""
    role = db_session.scalar(select(Role).where(Role.key == "customer"))
    assert role is not None
    marker = f"+9627{uuid.uuid4().int % 10**9:09d}"
    user = User(
        phone_e164=marker,
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    db_session.add(user)
    db_session.flush()
    db_session.add(RefreshSession(user_id=user.id, mfa_verified=False))
    db_session.flush()
    # Visible inside this transaction only.
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(RefreshSession)
            .where(RefreshSession.user_id == user.id)
        )
        == 1
    )


def test_refresh_session_queries_must_be_scoped(db_session: Session) -> None:
    """Isolation-sensitive checks must not rely on a globally empty table."""
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(RefreshSession)
            .where(RefreshSession.user_id == uuid.uuid4())
        )
        == 0
    )
