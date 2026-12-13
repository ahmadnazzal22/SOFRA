"""M2 — login brute-force protection (PostgreSQL, sofra_test only).

Covers the approved policy (5 failures/phone/15 min + 15 min block,
30 failures/IP/hour + 1 hour block), the reset-on-success semantics, the
trusted-proxy boundary for ``X-Forwarded-For``, account-enumeration neutrality,
and a real race across independent sessions/connections.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.api.deps import get_client_ip
from app.core.auth_settings import AuthSettings
from app.core.client_ip import resolve_client_ip
from app.models.authentication import AuthAuditLog, RefreshSession
from app.models.identity import Role, User
from app.services import login_rate_limit as login_rate_limit_module
from app.services.auth import AuthenticationRejected, login
from app.services.login_rate_limit import (
    IP_MAX_FAILURES,
    LOGIN_FAILED_EVENT,
    LOGIN_SUCCEEDED_EVENT,
    PHONE_MAX_FAILURES,
    LoginRateLimited,
    enforce_login_rate_limit,
    login_audit_details,
    phone_audit_key,
)
from app.services.password import hash_password

PASSWORD = "correct-horse-battery-staple"
CLIENT_IP = "203.0.113.10"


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
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


def _unique_phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


def _verified_user(session: Session, phone: str | None = None) -> User:
    role = session.scalar(select(Role).where(Role.key == "customer"))
    if role is None:
        role = Role(key="customer", name="Customer")
        session.add(role)
        session.flush()
    user = User(
        phone_e164=phone or _unique_phone(),
        password_hash=hash_password(PASSWORD),
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _record_failure(
    session: Session,
    settings: AuthSettings,
    *,
    phone: str,
    at: datetime,
    client_ip: str | None = CLIENT_IP,
) -> None:
    session.add(
        AuthAuditLog(
            event_type=LOGIN_FAILED_EVENT,
            created_at=at,
            details={
                "reason": "invalid_credentials",
                **login_audit_details(phone, settings, client_ip=client_ip),
            },
        )
    )
    session.flush()


# ---------------------------------------------------------------------------
# Sequential policy
# ---------------------------------------------------------------------------


def test_five_failures_block_the_sixth_attempt_even_with_the_right_password(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    user = _verified_user(db_session)
    for _ in range(PHONE_MAX_FAILURES):
        with pytest.raises(AuthenticationRejected):
            login(
                db_session,
                user.phone_e164,
                "wrong-horse-battery-staple",
                auth_settings,
                client_ip=CLIENT_IP,
            )

    with pytest.raises(LoginRateLimited) as error:
        login(
            db_session,
            user.phone_e164,
            PASSWORD,
            auth_settings,
            client_ip=CLIENT_IP,
        )
    assert error.value.retry_after_seconds > 0
    # The blocked attempt performed no credential work and created no session.
    assert (
        db_session.scalar(
            select(func.count(RefreshSession.id)).where(
                RefreshSession.user_id == user.id
            )
        )
        == 0
    )


def test_phone_block_expires_after_its_window(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    now = datetime.now(timezone.utc)
    for offset in range(PHONE_MAX_FAILURES):
        _record_failure(
            db_session,
            auth_settings,
            phone=phone,
            at=now - timedelta(minutes=16) + timedelta(seconds=offset),
        )
    # Outside the 15-minute window: allowed again.
    enforce_login_rate_limit(
        db_session, phone_e164=phone, settings=auth_settings, client_ip=None, now=now
    )

    # Inside the window: blocked.
    for offset in range(PHONE_MAX_FAILURES):
        _record_failure(
            db_session,
            auth_settings,
            phone=phone,
            at=now - timedelta(minutes=10) + timedelta(seconds=offset),
        )
    with pytest.raises(LoginRateLimited):
        enforce_login_rate_limit(
            db_session,
            phone_e164=phone,
            settings=auth_settings,
            client_ip=None,
            now=now,
        )


def test_login_rate_limit_reads_database_clock_after_lock(
    auth_settings: AuthSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    events: list[str] = []

    def acquire(_session: object, _keys: list[str]) -> None:
        events.append("lock")

    def read_clock(_session: object) -> datetime:
        events.append("clock")
        return datetime.now(timezone.utc)

    def last_success(*_args: object, **_kwargs: object) -> None:
        events.append("last_success")
        return None

    def stats(*_args: object, **kwargs: object) -> tuple[int, None]:
        events.append(f"stats:{kwargs['field']}")
        return 0, None

    monkeypatch.setattr(login_rate_limit_module, "_acquire_attempt_locks", acquire)
    monkeypatch.setattr(login_rate_limit_module, "database_now", read_clock)
    monkeypatch.setattr(login_rate_limit_module, "_last_success", last_success)
    monkeypatch.setattr(login_rate_limit_module, "_stats", stats)

    enforce_login_rate_limit(
        None,
        phone_e164="+962790000000",
        settings=auth_settings,
        client_ip=CLIENT_IP,
    )

    assert events == [
        "lock",
        "clock",
        "last_success",
        "stats:phone_key",
        "stats:client_ip",
    ]


def test_successful_login_resets_the_phone_counter(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    now = datetime.now(timezone.utc)
    for offset in range(PHONE_MAX_FAILURES):
        _record_failure(
            db_session,
            auth_settings,
            phone=phone,
            at=now - timedelta(seconds=120 - offset),
        )
    db_session.add(
        AuthAuditLog(
            event_type=LOGIN_SUCCEEDED_EVENT,
            created_at=now - timedelta(seconds=30),
            details=login_audit_details(phone, auth_settings),
        )
    )
    db_session.flush()

    # Failures before the last success are forgiven.
    enforce_login_rate_limit(
        db_session, phone_e164=phone, settings=auth_settings, client_ip=None, now=now
    )

    # ... but fresh failures after the success block again.
    for offset in range(PHONE_MAX_FAILURES):
        _record_failure(
            db_session,
            auth_settings,
            phone=phone,
            at=now - timedelta(seconds=20 - offset),
        )
    with pytest.raises(LoginRateLimited):
        enforce_login_rate_limit(
            db_session,
            phone_e164=phone,
            settings=auth_settings,
            client_ip=None,
            now=now,
        )


def test_ip_limit_blocks_regardless_of_phone_rotation(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    now = datetime.now(timezone.utc)
    rotated_phone = _unique_phone()
    for index in range(IP_MAX_FAILURES - 1):
        _record_failure(
            db_session,
            auth_settings,
            phone=_unique_phone(),
            at=now - timedelta(minutes=30) + timedelta(seconds=index),
        )
    # Just below the limit: a different phone from the same IP is allowed.
    enforce_login_rate_limit(
        db_session,
        phone_e164=rotated_phone,
        settings=auth_settings,
        client_ip=CLIENT_IP,
        now=now,
    )

    _record_failure(
        db_session,
        auth_settings,
        phone=_unique_phone(),
        at=now - timedelta(seconds=1),
    )
    # At the limit: rotating the phone number does not help.
    for candidate in (rotated_phone, _unique_phone(), _unique_phone()):
        with pytest.raises(LoginRateLimited):
            enforce_login_rate_limit(
                db_session,
                phone_e164=candidate,
                settings=auth_settings,
                client_ip=CLIENT_IP,
                now=now,
            )
    # A different IP for a clean phone is unaffected.
    enforce_login_rate_limit(
        db_session,
        phone_e164=_unique_phone(),
        settings=auth_settings,
        client_ip="198.51.100.77",
        now=now,
    )


def test_ip_block_expires_after_one_hour(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    now = datetime.now(timezone.utc)
    for index in range(IP_MAX_FAILURES):
        _record_failure(
            db_session,
            auth_settings,
            phone=_unique_phone(),
            at=now - timedelta(minutes=61) + timedelta(seconds=index),
        )
    enforce_login_rate_limit(
        db_session,
        phone_e164=_unique_phone(),
        settings=auth_settings,
        client_ip=CLIENT_IP,
        now=now,
    )


def test_blocked_phone_and_unknown_phone_are_indistinguishable(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    known = _verified_user(db_session)
    unknown = _unique_phone()
    now = datetime.now(timezone.utc)
    for phone in (known.phone_e164, unknown):
        for offset in range(PHONE_MAX_FAILURES):
            _record_failure(
                db_session,
                auth_settings,
                phone=phone,
                at=now - timedelta(seconds=5 - offset),
                client_ip=None,
            )

    messages = set()
    for phone in (known.phone_e164, unknown):
        with pytest.raises(LoginRateLimited) as error:
            enforce_login_rate_limit(
                db_session,
                phone_e164=phone,
                settings=auth_settings,
                client_ip=None,
                now=now,
            )
        messages.add(str(error.value))
    assert messages == {"Too many attempts. Please try again later."}


def test_phone_key_is_not_the_raw_number(auth_settings: AuthSettings) -> None:
    phone = "+962790000555"
    key = phone_audit_key(phone, auth_settings)
    assert phone not in key
    assert len(key) == 64
    other = AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"z" * 32,
    )
    assert phone_audit_key(phone, other) != key


# ---------------------------------------------------------------------------
# Trusted proxy boundary (no database)
# ---------------------------------------------------------------------------


def test_forwarded_for_is_ignored_from_an_untrusted_peer() -> None:
    assert (
        resolve_peer("10.1.2.3", "203.0.113.99, 10.1.2.3", frozenset({"10.0.0.1"}))
        == "10.1.2.3"
    )


def test_forwarded_for_is_honoured_from_a_trusted_proxy() -> None:
    assert (
        resolve_peer("10.0.0.1", "203.0.113.99, 10.0.0.1", frozenset({"10.0.0.1"}))
        == "203.0.113.99"
    )
    # Multiple untrusted hops: the closest untrusted one is the client.
    assert (
        resolve_peer(
            "10.0.0.1",
            "203.0.113.99, 198.51.100.7, 10.0.0.1",
            frozenset({"10.0.0.1"}),
        )
        == "198.51.100.7"
    )


def test_malformed_forwarded_for_falls_back_to_the_peer() -> None:
    trusted = frozenset({"10.0.0.1"})
    assert resolve_peer("10.0.0.1", "not-an-ip", trusted) == "10.0.0.1"
    assert resolve_peer(None, "203.0.113.99", trusted) == "unknown"


def test_client_ip_dependency_uses_the_trusted_proxy_set() -> None:
    settings = AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"o" * 32,
        trusted_proxy_ips=frozenset({"10.0.0.1"}),
    )
    request = Request(
        {
            "type": "http",
            "headers": [(b"x-forwarded-for", b"203.0.113.55")],
            "client": ("10.0.0.1", 12345),
        }
    )
    assert get_client_ip(request, settings) == "203.0.113.55"

    spoofed = Request(
        {
            "type": "http",
            "headers": [(b"x-forwarded-for", b"203.0.113.55")],
            "client": ("10.9.9.9", 12345),
        }
    )
    assert get_client_ip(spoofed, settings) == "10.9.9.9"


def resolve_peer(
    peer: str | None, forwarded: str | None, trusted: frozenset[str]
) -> str:
    return resolve_client_ip(peer, forwarded, trusted)


# ---------------------------------------------------------------------------
# Concurrency: exactly the allowed number of failures commit
# ---------------------------------------------------------------------------


class LoginRaceEnvironment:
    """Committed accounts + cleanup for rows the race creates."""

    def __init__(self, engine: Engine, settings: AuthSettings, purge_audit) -> None:
        self.engine = engine
        self.settings = settings
        self._purge_audit = purge_audit
        self._user_ids: list[uuid.UUID] = []
        self._phones: list[str] = []
        self._role_created = False

    def create_account(self, phone: str) -> uuid.UUID:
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
                phone_e164=phone,
                password_hash=hash_password(PASSWORD),
                role_id=role.id,
                status="active",
                phone_verified_at=datetime.now(timezone.utc),
            )
            db.add(user)
            db.commit()
            self._user_ids.append(user.id)
        self._phones.append(phone)
        return user.id

    def cleanup(self) -> None:
        """Remove only this environment's rows.

        ``auth_audit_logs`` is append-only, so audit rows are removed through the
        privileged id-scoped maintenance function (never a plain DELETE), before
        the users that reference them are deleted.
        """
        keys = [phone_audit_key(phone, self.settings) for phone in self._phones]
        with Session(self.engine) as db:
            audit_ids = list(
                db.scalars(
                    select(AuthAuditLog.id).where(
                        or_(
                            AuthAuditLog.details.op("->>")("phone_key").in_(keys),
                            AuthAuditLog.actor_user_id.in_(self._user_ids),
                            AuthAuditLog.subject_user_id.in_(self._user_ids),
                        )
                    )
                )
            )
        self._purge_audit(audit_ids)
        with Session(self.engine) as db:
            if self._user_ids:
                db.execute(delete(User).where(User.id.in_(self._user_ids)))
            if self._role_created:
                db.execute(
                    text(
                        "DELETE FROM roles WHERE key = 'customer' AND NOT EXISTS "
                        "(SELECT 1 FROM users WHERE role_id = roles.id)"
                    )
                )
            db.commit()


@pytest.fixture
def login_race_env(
    test_engine: Engine, auth_settings: AuthSettings, purge_audit_rows
) -> Generator[LoginRaceEnvironment, None, None]:
    env = LoginRaceEnvironment(test_engine, auth_settings, purge_audit_rows)
    yield env
    env.cleanup()


def test_concurrent_attempts_allow_exactly_the_failure_budget(
    login_race_env: LoginRaceEnvironment,
) -> None:
    phone = _unique_phone()
    login_race_env.create_account(phone)
    attempts = 8
    barrier = threading.Barrier(attempts)
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker() -> None:
        barrier.wait()
        with Session(login_race_env.engine) as db:
            try:
                login(
                    db,
                    phone,
                    "wrong-horse-battery-staple",
                    login_race_env.settings,
                    client_ip=CLIENT_IP,
                )
                db.commit()
                outcome = "accepted"
            except AuthenticationRejected:
                outcome = "invalid"
            except LoginRateLimited:
                outcome = "throttled"
            except Exception as exc:  # pragma: no cover - regression signal
                outcome = f"unexpected:{type(exc).__name__}"
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(attempts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
        assert not thread.is_alive(), "a login thread hung"

    assert "accepted" not in outcomes
    assert outcomes.count("invalid") == PHONE_MAX_FAILURES
    assert outcomes.count("throttled") == attempts - PHONE_MAX_FAILURES
