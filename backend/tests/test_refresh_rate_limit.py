"""Refresh-endpoint abuse protection (Phase C approval).

Policy:
* 30 invalid refresh attempts per IP / 10 minutes → 15 minute block;
* 10 rotations per session / 5 minutes → 429 + Retry-After;
* rate limiting never revokes a session (reuse detection still does);
* bounded audit growth, no raw token stored, DB clock only.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable, Generator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.routes.auth import refresh_route
from app.core.auth_settings import AuthSettings
from app.models.authentication import AuthAuditLog
from app.models.identity import Role, User
from app.schemas.auth import RefreshRequest
from app.services import refresh_rate_limit as refresh_rate_limit_module
from app.services.password import hash_password
from app.services.refresh import rotate_refresh_token
from app.services.refresh_rate_limit import (
    INVALID_IP_LIMIT,
    IP_BLOCKED_EVENT,
    ROTATED_EVENT,
    SESSION_ROTATION_LIMIT,
    RefreshRateLimited,
    enforce_invalid_attempt_ip_limit,
    enforce_session_rotation_budget,
    is_well_formed_token,
    record_invalid_attempt,
)
from app.services.sessions import create_session_and_refresh

CLIENT_IP = "198.51.100.90"
OTHER_IP = "198.51.100.91"


@pytest.fixture
def auth_settings() -> AuthSettings:
    return AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"o" * 32,
    )


@pytest.fixture
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _verified_user(session: Session) -> User:
    role = session.scalar(select(Role).where(Role.key == "customer"))
    if role is None:
        role = Role(key="customer", name="Customer")
        session.add(role)
        session.flush()
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _rejected(session: Session, *, ip: str, at: datetime) -> AuthAuditLog:
    row = AuthAuditLog(
        event_type="auth.refresh.rejected",
        created_at=at,
        details={"reason": "invalid_refresh_token", "client_ip": ip},
    )
    session.add(row)
    return row


def _rotated(session: Session, *, session_id: uuid.UUID, at: datetime) -> AuthAuditLog:
    row = AuthAuditLog(
        event_type=ROTATED_EVENT,
        created_at=at,
        details={"session_id": str(session_id)},
    )
    session.add(row)
    return row


# ---------------------------------------------------------------------------
# Token shape
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "token, expected",
    [
        ("a" * 64, True),
        ("Ab_c09-_" * 8, True),
        ("a" * 63, False),
        ("a" * 65, False),
        ("a" * 63 + "!", False),
        ("a" * 63 + " ", False),
        ("", False),
        ("x" * 32, False),
    ],
)
def test_token_shape_check(token: str, expected: bool) -> None:
    assert is_well_formed_token(token) is expected


def test_refresh_rate_limit_reads_database_clock_after_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class ScalarSession:
        def scalar(self, _statement: object) -> None:
            return None

    def acquire(_session: object, _keys: list[str]) -> None:
        events.append("lock")

    def read_clock(_session: object) -> datetime:
        events.append("clock")
        return datetime.now(timezone.utc)

    def count(*_args: object, **_kwargs: object) -> tuple[int, None]:
        events.append("count")
        return 0, None

    monkeypatch.setattr(refresh_rate_limit_module, "acquire_transaction_locks", acquire)
    monkeypatch.setattr(refresh_rate_limit_module, "database_now", read_clock)
    monkeypatch.setattr(refresh_rate_limit_module, "_count_rejections", count)

    enforce_invalid_attempt_ip_limit(ScalarSession(), client_ip=CLIENT_IP)

    assert events == ["lock", "clock", "count"]


def test_session_rotation_budget_reads_database_clock_after_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class ScalarSession:
        def scalar(self, _statement: object) -> int:
            events.append("count")
            return 0

    def acquire(_session: object, _keys: list[str]) -> None:
        events.append("lock")

    def read_clock(_session: object) -> datetime:
        events.append("clock")
        return datetime.now(timezone.utc)

    monkeypatch.setattr(refresh_rate_limit_module, "acquire_transaction_locks", acquire)
    monkeypatch.setattr(refresh_rate_limit_module, "database_now", read_clock)

    enforce_session_rotation_budget(ScalarSession(), uuid.uuid4())

    assert events == ["lock", "clock", "count"]


def test_record_invalid_attempt_locks_before_clock_and_uses_statement_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class WriteSession:
        row: AuthAuditLog | None = None

        def add(self, row: AuthAuditLog) -> None:
            events.append("add")
            self.row = row

        def commit(self) -> None:
            events.append("commit")

    def acquire(_session: object, _keys: list[str]) -> None:
        events.append("lock")

    def read_clock(_session: object) -> datetime:
        events.append("clock")
        return datetime.now(timezone.utc)

    def count(*_args: object, **_kwargs: object) -> tuple[int, None]:
        events.append("count")
        return 0, None

    monkeypatch.setattr(refresh_rate_limit_module, "acquire_transaction_locks", acquire)
    monkeypatch.setattr(refresh_rate_limit_module, "database_now", read_clock)
    monkeypatch.setattr(refresh_rate_limit_module, "_count_rejections", count)
    session = WriteSession()

    record_invalid_attempt(session, client_ip=CLIENT_IP)

    assert events == ["lock", "clock", "count", "add", "commit"]
    assert session.row is not None
    assert str(session.row.created_at) == "clock_timestamp()"


@pytest.mark.parametrize("token", ["", "short", "a" * 40, "x" * 65 + "!"])
def test_malformed_refresh_attempts_are_rate_limited_and_recorded(
    token: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def enforce(_session: object, *, client_ip: str | None) -> None:
        calls.append(f"limit:{client_ip}")

    def record(_session: object, *, client_ip: str | None) -> None:
        calls.append(f"record:{client_ip}")

    monkeypatch.setattr(
        refresh_rate_limit_module, "enforce_invalid_attempt_ip_limit", enforce
    )
    monkeypatch.setattr(refresh_rate_limit_module, "record_invalid_attempt", record)

    with pytest.raises(HTTPException) as error:
        refresh_route(
            RefreshRequest(refresh_token=token),
            session=None,
            settings=None,
            client_ip=CLIENT_IP,
        )

    assert error.value.status_code == 401
    assert error.value.detail == "Refresh session is unavailable."
    assert calls == [f"limit:{CLIENT_IP}", f"record:{CLIENT_IP}"]


def test_refresh_rate_limited_malformed_attempt_is_not_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def enforce(_session: object, *, client_ip: str | None) -> None:
        raise RefreshRateLimited(30)

    def record(*_args: object, **_kwargs: object) -> None:
        pytest.fail("blocked malformed request must not be recorded")

    monkeypatch.setattr(
        refresh_rate_limit_module, "enforce_invalid_attempt_ip_limit", enforce
    )
    monkeypatch.setattr(refresh_rate_limit_module, "record_invalid_attempt", record)

    with pytest.raises(HTTPException) as error:
        refresh_route(
            RefreshRequest(refresh_token="short"),
            session=None,
            settings=None,
            client_ip=CLIENT_IP,
        )

    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "30"


def test_ip_lockout_marker_survives_the_rejection_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(timezone.utc)
    blocked_at = now - timedelta(minutes=11)

    class BlockedSession:
        def scalar(self, _statement: object) -> datetime:
            return blocked_at

    monkeypatch.setattr(
        refresh_rate_limit_module,
        "acquire_transaction_locks",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(refresh_rate_limit_module, "database_now", lambda _session: now)
    monkeypatch.setattr(
        refresh_rate_limit_module,
        "_count_rejections",
        lambda *_args, **_kwargs: pytest.fail(
            "an active lockout must be checked before the shorter failure window"
        ),
    )

    with pytest.raises(RefreshRateLimited) as error:
        enforce_invalid_attempt_ip_limit(BlockedSession(), client_ip=CLIENT_IP)

    assert 0 < error.value.retry_after_seconds <= 4 * 60


def test_threshold_persists_an_ip_lockout_marker(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime.now(timezone.utc)
    events: list[str] = []

    class BlockedSession:
        marker: AuthAuditLog | None = None

        def scalar(self, _statement: object) -> None:
            return None

        def add(self, row: AuthAuditLog) -> None:
            self.marker = row
            events.append("add")

        def commit(self) -> None:
            events.append("commit")

    monkeypatch.setattr(
        refresh_rate_limit_module,
        "acquire_transaction_locks",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setattr(refresh_rate_limit_module, "database_now", lambda _session: now)
    monkeypatch.setattr(
        refresh_rate_limit_module,
        "_count_rejections",
        lambda *_args, **_kwargs: (INVALID_IP_LIMIT, now - timedelta(seconds=1)),
    )
    session = BlockedSession()

    with pytest.raises(RefreshRateLimited):
        enforce_invalid_attempt_ip_limit(session, client_ip=CLIENT_IP)

    assert events == ["add", "commit"]
    assert session.marker is not None
    assert session.marker.event_type == IP_BLOCKED_EVENT
    assert session.marker.details == {
        "reason": "rate_limited",
        "client_ip": CLIENT_IP,
    }


# ---------------------------------------------------------------------------
# Per-IP invalid attempts
# ---------------------------------------------------------------------------


def test_ip_is_blocked_after_thirty_invalid_attempts(db_session: Session) -> None:
    now = datetime.now(timezone.utc)
    for offset in range(INVALID_IP_LIMIT - 1):
        _rejected(
            db_session,
            ip=CLIENT_IP,
            at=now - timedelta(minutes=5) + timedelta(seconds=offset),
        )
    db_session.flush()

    enforce_invalid_attempt_ip_limit(
        db_session, client_ip=CLIENT_IP, now=now
    )  # 29 failures: still allowed

    _rejected(db_session, ip=CLIENT_IP, at=now - timedelta(seconds=1))
    db_session.flush()
    with pytest.raises(RefreshRateLimited) as error:
        enforce_invalid_attempt_ip_limit(db_session, client_ip=CLIENT_IP, now=now)
    assert error.value.retry_after_seconds > 0
    assert str(error.value) == "Too many attempts. Please try again later."

    # A different IP is unaffected.
    enforce_invalid_attempt_ip_limit(db_session, client_ip=OTHER_IP, now=now)


def test_ip_block_expires_after_the_window_passes(db_session: Session) -> None:
    now = datetime.now(timezone.utc)
    for offset in range(INVALID_IP_LIMIT):
        _rejected(
            db_session,
            ip=CLIENT_IP,
            at=now - timedelta(minutes=11) + timedelta(seconds=offset),
        )
    db_session.flush()
    # Outside the 10-minute window: allowed again.
    enforce_invalid_attempt_ip_limit(db_session, client_ip=CLIENT_IP, now=now)


def test_no_client_ip_means_no_ip_counting(db_session: Session) -> None:
    now = datetime.now(timezone.utc)
    for offset in range(INVALID_IP_LIMIT):
        _rejected(db_session, ip=CLIENT_IP, at=now)
    db_session.flush()
    enforce_invalid_attempt_ip_limit(db_session, client_ip=None, now=now)


def test_rejected_attempt_recording_is_bounded(db_session: Session) -> None:
    now = datetime.now(timezone.utc)
    for offset in range(60):
        _rejected(db_session, ip=CLIENT_IP, at=now - timedelta(seconds=30))
    db_session.flush()

    record_invalid_attempt(db_session, client_ip=CLIENT_IP, now=now)
    # The hard cap prevents unbounded growth even if the caller ignores the 429.
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(AuthAuditLog)
            .where(
                AuthAuditLog.event_type == "auth.refresh.rejected",
                AuthAuditLog.details.op("->>")("client_ip") == CLIENT_IP,
            )
        )
        == 60
    )


# ---------------------------------------------------------------------------
# Per-session rotation budget
# ---------------------------------------------------------------------------


def test_session_rotation_budget_blocks_the_eleventh_rotation(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    user = _verified_user(db_session)
    refresh_session, raw_token = create_session_and_refresh(db_session, user)
    now = datetime.now(timezone.utc)
    for offset in range(SESSION_ROTATION_LIMIT):
        _rotated(
            db_session,
            session_id=refresh_session.id,
            at=now - timedelta(seconds=60 - offset),
        )
    db_session.flush()

    with pytest.raises(RefreshRateLimited):
        rotate_refresh_token(db_session, raw_token, auth_settings)


def test_rotation_budget_never_revokes_the_session(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    user = _verified_user(db_session)
    refresh_session, raw_token = create_session_and_refresh(db_session, user)
    now = datetime.now(timezone.utc)
    for offset in range(SESSION_ROTATION_LIMIT):
        _rotated(
            db_session,
            session_id=refresh_session.id,
            at=now - timedelta(seconds=30 - offset),
        )
    db_session.flush()

    with pytest.raises(RefreshRateLimited):
        rotate_refresh_token(db_session, raw_token, auth_settings)
    db_session.refresh(refresh_session)
    # Rate limiting must never revoke: only reuse detection may do that.
    assert refresh_session.revoked_at is None
    assert refresh_session.revoke_reason is None


def test_rotation_budget_ignores_older_rotations(db_session: Session) -> None:
    session_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    for offset in range(SESSION_ROTATION_LIMIT):
        _rotated(
            db_session,
            session_id=session_id,
            at=now - timedelta(minutes=6) + timedelta(seconds=offset),
        )
    db_session.flush()
    enforce_session_rotation_budget(db_session, session_id, now=now)


# ---------------------------------------------------------------------------
# Concurrency: the lock admits exactly one attempt beyond the limit
# ---------------------------------------------------------------------------


def test_concurrent_invalid_attempts_admit_exactly_one_record(
    test_engine: Engine, purge_audit_rows: Callable[[list[uuid.UUID]], int]
) -> None:
    now = datetime.now(timezone.utc)
    seeded_ids: list[uuid.UUID] = []
    with Session(test_engine) as db:
        for offset in range(INVALID_IP_LIMIT - 1):
            row = _rejected(
                db,
                ip=CLIENT_IP,
                at=now - timedelta(minutes=5) + timedelta(seconds=offset),
            )
            db.flush()
            seeded_ids.append(row.id)
        db.commit()

    attempts = 6
    barrier = threading.Barrier(attempts)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        with Session(test_engine) as db:
            try:
                enforce_invalid_attempt_ip_limit(db, client_ip=CLIENT_IP)
                record_invalid_attempt(db, client_ip=CLIENT_IP)
                outcome = "recorded"
            except RefreshRateLimited:
                outcome = "blocked"
            except Exception as exc:  # pragma: no cover - regression signal
                outcome = f"unexpected:{type(exc).__name__}"
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(attempts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive(), "a refresh throttle thread hung"

    assert outcomes.count("recorded") == 1
    assert outcomes.count("blocked") == attempts - 1

    with Session(test_engine) as db:
        total = db.scalar(
            select(func.count())
            .select_from(AuthAuditLog)
            .where(
                AuthAuditLog.event_type == "auth.refresh.rejected",
                AuthAuditLog.details.op("->>")("client_ip") == CLIENT_IP,
            )
        )
        rows = list(
            db.scalars(
                select(AuthAuditLog.id).where(
                    AuthAuditLog.details.op("->>")("client_ip") == CLIENT_IP
                )
            )
        )
    assert total == INVALID_IP_LIMIT
    purge_audit_rows(seeded_ids + [row for row in rows if row not in seeded_ids])
