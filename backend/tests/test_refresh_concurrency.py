"""Refresh-token rotation concurrency tests on PostgreSQL (sofra_test).

These tests exercise the refresh race condition across real committed
transactions on separate pooled connections, so they cannot use the
rolled-back ``db_session`` fixture. Every test creates isolated data (unique
phone numbers) and the environment fixture deletes exactly the rows the
tests created; no TRUNCATE or other general cleanup is used.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache

import pytest
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import (
    AuthAuditLog,
    RefreshSession,
    RefreshTokenHistory,
)
from app.models.identity import Role, User
from app.services.password import hash_password
from app.services.refresh import (
    RefreshRejected,
    RefreshReuseDetected,
    rotate_refresh_token,
)
from app.services.sessions import create_session_and_refresh
from app.services.tokens import decode_access_token, hash_refresh_token


@pytest.fixture
def auth_settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"o" * 32,
    )


@lru_cache(maxsize=1)
def _password_hash() -> str:
    return hash_password("correct-horse-battery-staple")


def _unique_phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


@dataclass(frozen=True)
class RaceAccount:
    user_id: uuid.UUID
    refresh_session_id: uuid.UUID
    raw_token: str


class RefreshRaceEnvironment:
    """Creates committed refresh accounts and tracks rows for cleanup."""

    def __init__(self, engine: Engine, settings: AuthSettings, purge_audit) -> None:
        self.engine = engine
        self.settings = settings
        self._purge_audit = purge_audit
        self._user_ids: list[uuid.UUID] = []
        self._role_created = False

    def create_account(self) -> RaceAccount:
        with Session(self.engine) as db:
            role = db.scalar(select(Role).where(Role.key == "customer"))
            if role is None:
                db.execute(
                    insert(Role)
                    .values(key="customer", name="Customer")
                    .on_conflict_do_nothing(index_elements=["key"])
                )
                role = db.scalar(select(Role).where(Role.key == "customer"))
                self._role_created = True
            assert role is not None
            user = User(
                phone_e164=_unique_phone(),
                password_hash=_password_hash(),
                role_id=role.id,
                status="active",
                phone_verified_at=datetime.now(timezone.utc),
            )
            db.add(user)
            db.flush()
            refresh_session, raw_token = create_session_and_refresh(db, user)
            account = RaceAccount(
                user_id=user.id,
                refresh_session_id=refresh_session.id,
                raw_token=raw_token,
            )
            db.commit()
        self._user_ids.append(account.user_id)
        return account

    def cleanup(self) -> None:
        """Remove only this environment's rows.

        ``auth_audit_logs`` is append-only, so its rows go through the
        id-scoped maintenance function before the users are deleted.
        """
        if self._user_ids:
            with Session(self.engine) as db:
                audit_ids = list(
                    db.scalars(
                        select(AuthAuditLog.id).where(
                            or_(
                                AuthAuditLog.actor_user_id.in_(self._user_ids),
                                AuthAuditLog.subject_user_id.in_(self._user_ids),
                            )
                        )
                    )
                )
            self._purge_audit(audit_ids)
        with Session(self.engine) as db:
            if self._user_ids:
                # Sessions and token rows cascade from their user.
                db.execute(delete(User).where(User.id.in_(self._user_ids)))
            if self._role_created:
                db.execute(
                    text(
                        "DELETE FROM roles WHERE key = 'customer' "
                        "AND NOT EXISTS ("
                        "SELECT 1 FROM users WHERE role_id = roles.id)"
                    )
                )
            db.commit()


@pytest.fixture
def refresh_race_env(
    test_engine: Engine, auth_settings: AuthSettings, purge_audit_rows
) -> Generator[RefreshRaceEnvironment, None, None]:
    env = RefreshRaceEnvironment(test_engine, auth_settings, purge_audit_rows)
    yield env
    env.cleanup()


def _audit_event_counts(db: Session, user_id: uuid.UUID) -> dict[str, int]:
    rows = db.execute(
        select(AuthAuditLog.event_type, func.count())
        .where(
            or_(
                AuthAuditLog.actor_user_id == user_id,
                AuthAuditLog.subject_user_id == user_id,
            )
        )
        .group_by(AuthAuditLog.event_type)
    ).all()
    return {event_type: count for event_type, count in rows}


def _unconsumed_token_count(db: Session, session_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count())
        .select_from(RefreshTokenHistory)
        .where(
            RefreshTokenHistory.refresh_session_id == session_id,
            RefreshTokenHistory.consumed_at.is_(None),
        )
    )


def _token_row(db: Session, raw_token: str) -> RefreshTokenHistory:
    row = db.scalar(
        select(RefreshTokenHistory).where(
            RefreshTokenHistory.token_hash == hash_refresh_token(raw_token)
        )
    )
    assert row is not None
    return row


def _session_row(db: Session, session_id: uuid.UUID) -> RefreshSession:
    row = db.get(RefreshSession, session_id)
    assert row is not None
    return row


def _rotate_concurrently(
    env: RefreshRaceEnvironment, raw_token: str, *, threads: int
) -> list[str]:
    """Race independent sessions on the same refresh token.

    Each thread owns its own Session (and pooled connection); no Session is
    shared between threads. Outcomes are normalised to labels so assertions
    never depend on which thread happened to win.
    """
    barrier = threading.Barrier(threads)
    results: list[str] = []
    results_lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        outcome: str
        try:
            with Session(env.engine) as db:
                try:
                    rotate_refresh_token(db, raw_token, env.settings)
                    db.commit()
                    outcome = "success"
                except RefreshReuseDetected:
                    outcome = "reuse"
        except Exception as exc:
            outcome = f"unexpected:{type(exc).__name__}"
        with results_lock:
            results.append(outcome)

    workers = [threading.Thread(target=worker) for _ in range(threads)]
    for thread in workers:
        thread.start()
    for thread in workers:
        thread.join(timeout=60)
        assert not thread.is_alive(), "a rotation thread hung or deadlocked"
    return results


def _simulate_arriving_loser(env: RefreshRaceEnvironment, account: RaceAccount) -> str:
    """Replay the exact interleaving of two concurrent refresh requests.

    The loser's unlocked read happens before the winner's rotation commits,
    so its identity map holds ``consumed_at = None``; its locked reads happen
    only after the winner committed. Returns the winner's replacement token.
    """
    loser = Session(env.engine)
    try:
        stale_row = loser.scalar(
            select(RefreshTokenHistory).where(
                RefreshTokenHistory.token_hash == hash_refresh_token(account.raw_token)
            )
        )
        assert stale_row is not None and stale_row.consumed_at is None
        winner = Session(env.engine)
        try:
            _, replacement, _ = rotate_refresh_token(
                winner, account.raw_token, env.settings
            )
            winner.commit()
        finally:
            winner.close()
        # The loser acquires the locks only after the winner committed: it
        # must detect reuse and revoke the session, not crash on the
        # immutability trigger (which previously surfaced as HTTP 500).
        with pytest.raises(RefreshReuseDetected):
            rotate_refresh_token(loser, account.raw_token, env.settings)
        return replacement
    finally:
        loser.close()


def test_single_refresh_rotation_succeeds(
    refresh_race_env: RefreshRaceEnvironment,
) -> None:
    env = refresh_race_env
    account = env.create_account()
    with Session(env.engine) as db:
        access_token, replacement, expires_at = rotate_refresh_token(
            db, account.raw_token, env.settings
        )
        db.commit()
    assert replacement != account.raw_token
    claims = decode_access_token(access_token, env.settings)
    assert claims["sub"] == str(account.user_id)
    assert claims["sid"] == str(account.refresh_session_id)
    assert expires_at == claims["exp"]
    assert claims["exp"] - claims["iat"] == 120

    with Session(env.engine) as verify:
        old_row = _token_row(verify, account.raw_token)
        new_row = _token_row(verify, replacement)
        assert old_row.consumed_at is not None
        assert old_row.replaced_by_token_hash == hash_refresh_token(replacement)
        assert new_row.consumed_at is None
        assert new_row.replaced_by_token_hash is None
        assert _unconsumed_token_count(verify, account.refresh_session_id) == 1
        assert _session_row(verify, account.refresh_session_id).revoked_at is None
        assert _audit_event_counts(verify, account.user_id) == {
            "auth.session.created": 1,
            "auth.refresh.rotated": 1,
        }


def test_concurrent_same_token_deterministic_interleaving(
    refresh_race_env: RefreshRaceEnvironment,
) -> None:
    env = refresh_race_env
    account = env.create_account()
    replacement = _simulate_arriving_loser(env, account)

    with Session(env.engine) as verify:
        session_row = _session_row(verify, account.refresh_session_id)
        assert session_row.revoked_at is not None
        assert session_row.revoke_reason == "refresh_token_reuse"
        assert _audit_event_counts(verify, account.user_id) == {
            "auth.session.created": 1,
            "auth.refresh.rotated": 1,
            "auth.refresh.reuse_detected": 1,
        }

    # Strict policy: revoking the session for reuse also invalidates the
    # winner's fresh replacement token (it stays unconsumed but unusable).
    with Session(env.engine) as db:
        with pytest.raises(RefreshRejected) as exc_info:
            rotate_refresh_token(db, replacement, env.settings)
        assert type(exc_info.value) is RefreshRejected


def test_concurrent_rotations_exactly_one_succeeds(
    refresh_race_env: RefreshRaceEnvironment,
) -> None:
    env = refresh_race_env
    account = env.create_account()
    outcomes = _rotate_concurrently(env, account.raw_token, threads=5)
    assert sorted(outcomes) == ["reuse"] * 4 + ["success"]

    with Session(env.engine) as verify:
        session_row = _session_row(verify, account.refresh_session_id)
        assert session_row.revoked_at is not None
        assert session_row.revoke_reason == "refresh_token_reuse"
        assert _audit_event_counts(verify, account.user_id) == {
            "auth.session.created": 1,
            "auth.refresh.rotated": 1,
            "auth.refresh.reuse_detected": 1,
        }


def test_session_revoked_once_on_reuse_detection(
    refresh_race_env: RefreshRaceEnvironment,
) -> None:
    env = refresh_race_env
    account = env.create_account()
    with Session(env.engine) as db:
        _, replacement, _ = rotate_refresh_token(db, account.raw_token, env.settings)
        db.commit()
    with Session(env.engine) as db:
        with pytest.raises(RefreshReuseDetected):
            rotate_refresh_token(db, account.raw_token, env.settings)
    with Session(env.engine) as verify:
        session_row = _session_row(verify, account.refresh_session_id)
        assert session_row.revoked_at is not None
        assert session_row.revoke_reason == "refresh_token_reuse"
        assert _audit_event_counts(verify, account.user_id) == {
            "auth.session.created": 1,
            "auth.refresh.rotated": 1,
            "auth.refresh.reuse_detected": 1,
        }

    # A second reuse report is detected but must not double-revoke or
    # double-audit the session.
    with Session(env.engine) as db:
        with pytest.raises(RefreshReuseDetected):
            rotate_refresh_token(db, account.raw_token, env.settings)
    with Session(env.engine) as verify:
        counts = _audit_event_counts(verify, account.user_id)
        assert counts["auth.refresh.reuse_detected"] == 1

    # Strict policy: the replacement token is unusable once the session was
    # revoked for reuse.
    with Session(env.engine) as db:
        with pytest.raises(RefreshRejected) as exc_info:
            rotate_refresh_token(db, replacement, env.settings)
        assert type(exc_info.value) is RefreshRejected


def test_reuse_is_detected_after_multiple_rotations(
    refresh_race_env: RefreshRaceEnvironment,
) -> None:
    env = refresh_race_env
    account = env.create_account()
    tokens = [account.raw_token]
    for _ in range(3):
        with Session(env.engine) as db:
            _, next_token, _ = rotate_refresh_token(db, tokens[-1], env.settings)
            db.commit()
        tokens.append(next_token)

    # Replaying any older token, even after several successful rotations,
    # must be detected as reuse and revoke the session.
    for stale_token in tokens[:-1]:
        with Session(env.engine) as db:
            with pytest.raises(RefreshReuseDetected):
                rotate_refresh_token(db, stale_token, env.settings)

    with Session(env.engine) as verify:
        for current_token, next_token in zip(tokens, tokens[1:]):
            row = _token_row(verify, current_token)
            assert row.consumed_at is not None
            assert row.replaced_by_token_hash == hash_refresh_token(next_token)
        final_row = _token_row(verify, tokens[-1])
        assert final_row.consumed_at is None
        assert final_row.replaced_by_token_hash is None
        assert _unconsumed_token_count(verify, account.refresh_session_id) == 1
        session_row = _session_row(verify, account.refresh_session_id)
        assert session_row.revoked_at is not None
        assert _audit_event_counts(verify, account.user_id) == {
            "auth.session.created": 1,
            "auth.refresh.rotated": 3,
            # All three replays raise RefreshReuseDetected, but the
            # revocation and its audit event are written exactly once.
            "auth.refresh.reuse_detected": 1,
        }


def test_concurrent_race_keeps_single_current_token(
    refresh_race_env: RefreshRaceEnvironment,
) -> None:
    env = refresh_race_env
    account = env.create_account()
    outcomes = _rotate_concurrently(env, account.raw_token, threads=4)
    assert sorted(outcomes) == ["reuse"] * 3 + ["success"]

    with Session(env.engine) as verify:
        total = verify.scalar(
            select(func.count())
            .select_from(RefreshTokenHistory)
            .where(RefreshTokenHistory.refresh_session_id == account.refresh_session_id)
        )
        # Only the original (now consumed) row and the winner's replacement
        # exist: exactly one current token per session, so the partial
        # unique index invariant holds after the race.
        assert total == 2
        assert _unconsumed_token_count(verify, account.refresh_session_id) == 1


def test_transaction_and_connection_survive_failed_rotation(
    refresh_race_env: RefreshRaceEnvironment,
) -> None:
    env = refresh_race_env
    account = env.create_account()
    loser = Session(env.engine)
    try:
        stale_row = loser.scalar(
            select(RefreshTokenHistory).where(
                RefreshTokenHistory.token_hash == hash_refresh_token(account.raw_token)
            )
        )
        assert stale_row is not None and stale_row.consumed_at is None
        winner = Session(env.engine)
        try:
            _, replacement, _ = rotate_refresh_token(
                winner, account.raw_token, env.settings
            )
            winner.commit()
        finally:
            winner.close()
        with pytest.raises(RefreshReuseDetected):
            rotate_refresh_token(loser, account.raw_token, env.settings)
        # The reuse path commits before raising, so the loser's session and
        # connection remain usable afterwards instead of being left in an
        # aborted transaction.
        alive = loser.scalar(
            select(func.count()).select_from(User).where(User.id == account.user_id)
        )
        assert alive == 1
    finally:
        loser.close()

    with Session(env.engine) as verify:
        old_row = _token_row(verify, account.raw_token)
        new_row = _token_row(verify, replacement)
        assert old_row.consumed_at is not None
        assert old_row.replaced_by_token_hash == hash_refresh_token(replacement)
        assert new_row.consumed_at is None
        assert _unconsumed_token_count(verify, account.refresh_session_id) == 1
        session_row = _session_row(verify, account.refresh_session_id)
        assert session_row.revoked_at is not None
        assert _audit_event_counts(verify, account.user_id) == {
            "auth.session.created": 1,
            "auth.refresh.rotated": 1,
            "auth.refresh.reuse_detected": 1,
        }


def test_repeated_concurrent_rounds_stay_consistent(
    refresh_race_env: RefreshRaceEnvironment,
) -> None:
    env = refresh_race_env
    for _ in range(3):
        account = env.create_account()
        outcomes = _rotate_concurrently(env, account.raw_token, threads=4)
        assert sorted(outcomes) == ["reuse"] * 3 + ["success"]
        with Session(env.engine) as verify:
            assert _unconsumed_token_count(verify, account.refresh_session_id) == 1
            assert _audit_event_counts(verify, account.user_id) == {
                "auth.session.created": 1,
                "auth.refresh.rotated": 1,
                "auth.refresh.reuse_detected": 1,
            }
