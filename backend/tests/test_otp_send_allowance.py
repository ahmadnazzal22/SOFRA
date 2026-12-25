"""P0-2: a failed delivery must not permanently burn the send allowance.

Database-backed (``sofra_test`` only), following the same isolation rules as
``test_otp_verification_protection.py``: sequential scenarios run inside a
rolled-back transaction with an explicit clock, concurrency scenarios commit
real rows and delete exactly what they created.

These tests are written to run when ``TEST_DATABASE_URL`` is configured. They
do not run (and must not be counted as passing) without it.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import PhoneVerificationCode, PhoneVerificationLimit
from app.services.otp import (
    OtpRateLimited,
    consume_failed_delivery,
    issue_otp,
)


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


def _unique_phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


def _limit(session: Session, phone: str, purpose: str = "registration"):
    session.expire_all()
    return session.get(PhoneVerificationLimit, (phone, purpose))


def _sends(session: Session, phone: str) -> int:
    limit = _limit(session, phone)
    assert limit is not None
    return limit.sends_in_window


# ---------------------------------------------------------------------------
# Sequential refund semantics (rolled-back transaction, explicit clock)
# ---------------------------------------------------------------------------


def test_definitive_failure_refunds_the_reserved_allowance(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    record, _ = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    assert _sends(db_session, phone) == 1

    consume_failed_delivery(
        db_session,
        record.id,
        refund_allowance=True,
        now=start + timedelta(seconds=1),
    )

    assert _sends(db_session, phone) == 0
    assert record.consumed_at is not None


def test_uncertain_outcome_keeps_the_allowance_charged(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """A timeout or 5xx may have delivered: the send stays counted."""
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    record, _ = issue_otp(db_session, phone, "registration", auth_settings, now=start)

    consume_failed_delivery(
        db_session,
        record.id,
        refund_allowance=False,
        now=start + timedelta(seconds=1),
    )

    assert _sends(db_session, phone) == 1
    assert record.consumed_at is not None


def test_refund_is_idempotent_for_one_code(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    record, _ = issue_otp(db_session, phone, "registration", auth_settings, now=start)

    consume_failed_delivery(db_session, record.id, now=start + timedelta(seconds=1))
    consume_failed_delivery(db_session, record.id, now=start + timedelta(seconds=2))

    assert _sends(db_session, phone) == 0


def test_three_failed_deliveries_do_not_exhaust_the_hourly_limit(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """The audit's lockout scenario: an outage must not block the user for an hour."""
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    clock = start
    for _ in range(3):
        record, _ = issue_otp(
            db_session, phone, "registration", auth_settings, now=clock
        )
        consume_failed_delivery(
            db_session, record.id, now=clock + timedelta(seconds=1)
        )
        clock = clock + timedelta(seconds=61)

    assert _sends(db_session, phone) == 0
    # A fourth request inside the same hour is still accepted.
    record, _ = issue_otp(db_session, phone, "registration", auth_settings, now=clock)
    assert record.id is not None


def test_successful_sends_remain_rate_limited(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    clock = start
    for _ in range(3):
        issue_otp(db_session, phone, "registration", auth_settings, now=clock)
        clock = clock + timedelta(seconds=61)

    assert _sends(db_session, phone) == 3
    with pytest.raises(OtpRateLimited, match="hourly"):
        issue_otp(db_session, phone, "registration", auth_settings, now=clock)


def test_refund_does_not_shorten_the_resend_cooldown(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    record, _ = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    consume_failed_delivery(db_session, record.id, now=start + timedelta(seconds=1))

    with pytest.raises(OtpRateLimited, match="wait"):
        issue_otp(
            db_session,
            phone,
            "registration",
            auth_settings,
            now=start + timedelta(seconds=2),
        )


def test_refund_never_drives_the_counter_negative(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    record, _ = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    limit = _limit(db_session, phone)
    assert limit is not None
    limit.sends_in_window = 0
    db_session.flush()

    consume_failed_delivery(db_session, record.id, now=start + timedelta(seconds=1))

    assert _sends(db_session, phone) == 0


def test_a_superseded_code_is_never_refunded(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """A newer issuance consumed the older row; a refund would be a bypass."""
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    first, _ = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    second, _ = issue_otp(
        db_session,
        phone,
        "registration",
        auth_settings,
        now=start + timedelta(seconds=61),
    )
    assert _sends(db_session, phone) == 2

    consume_failed_delivery(
        db_session, first.id, now=start + timedelta(seconds=62)
    )

    assert _sends(db_session, phone) == 2
    assert second.consumed_at is None


# ---------------------------------------------------------------------------
# Concurrency (real committed transactions, separate connections)
# ---------------------------------------------------------------------------


class SendAllowanceEnvironment:
    """Issues committed OTP rows and deletes exactly what it created."""

    def __init__(self, engine: Engine, settings: AuthSettings) -> None:
        self.engine = engine
        self.settings = settings
        self._phones: list[str] = []

    def track(self, phone: str) -> str:
        self._phones.append(phone)
        return phone

    def issue(self, phone: str, now: datetime) -> str:
        with Session(self.engine) as db:
            record, _ = issue_otp(
                db, phone, "registration", self.settings, now=now
            )
            db.commit()
            return str(record.id)

    def fail(self, record_id: str, now: datetime, *, refund: bool) -> None:
        with Session(self.engine) as db:
            consume_failed_delivery(
                db,
                uuid.UUID(record_id),
                refund_allowance=refund,
                now=now,
            )

    def sends(self, phone: str) -> int:
        with Session(self.engine) as db:
            limit = db.scalar(
                select(PhoneVerificationLimit).where(
                    PhoneVerificationLimit.phone_e164 == phone
                )
            )
            return 0 if limit is None else limit.sends_in_window

    def cleanup(self) -> None:
        with Session(self.engine) as db:
            for phone in self._phones:
                db.execute(
                    delete(PhoneVerificationCode).where(
                        PhoneVerificationCode.phone_e164 == phone
                    )
                )
                db.execute(
                    delete(PhoneVerificationLimit).where(
                        PhoneVerificationLimit.phone_e164 == phone
                    )
                )
            db.commit()


@pytest.fixture
def allowance_env(
    test_engine: Engine, auth_settings: AuthSettings
) -> Generator[SendAllowanceEnvironment, None, None]:
    environment = SendAllowanceEnvironment(test_engine, auth_settings)
    try:
        yield environment
    finally:
        environment.cleanup()


def test_concurrent_issues_reserve_exactly_one_send(
    allowance_env: SendAllowanceEnvironment,
) -> None:
    phone = allowance_env.track(_unique_phone())
    now = datetime.now(timezone.utc)
    barrier = threading.Barrier(3)
    results: list[str] = []
    errors: list[Exception] = []

    def attempt() -> None:
        barrier.wait()
        try:
            results.append(allowance_env.issue(phone, now))
        except OtpRateLimited as exc:
            errors.append(exc)

    threads = [threading.Thread(target=attempt) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=20)

    assert len(results) == 1
    assert len(errors) == 2
    assert allowance_env.sends(phone) == 1


def test_refund_does_not_let_a_concurrent_request_bypass_the_cooldown(
    allowance_env: SendAllowanceEnvironment,
) -> None:
    phone = allowance_env.track(_unique_phone())
    start = datetime.now(timezone.utc)
    record_id = allowance_env.issue(phone, start)
    allowance_env.fail(record_id, start + timedelta(seconds=1), refund=True)
    assert allowance_env.sends(phone) == 0

    with pytest.raises(OtpRateLimited):
        allowance_env.issue(phone, start + timedelta(seconds=2))
    assert allowance_env.sends(phone) == 0
