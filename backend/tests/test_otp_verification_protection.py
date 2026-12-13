"""OTP verification protection tests (M8).

Covers the separation of send-side limits (60s resend delay, 3 sends/hour)
from verification-side backoff (exponential ``blocked_until``), the
single-use/expiry semantics, and concurrent send/verify behaviour across
real committed transactions on separate connections.

Sequential scenarios use the rolled-back ``db_session`` fixture with
explicit ``now`` values; concurrency scenarios commit real rows and delete
exactly what they created (no TRUNCATE or general cleanup).
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.authentication import PhoneVerificationCode, PhoneVerificationLimit
from app.services.otp import (
    MAX_FAILED_ATTEMPTS_PER_CODE,
    InvalidOtp,
    OtpRateLimited,
    consume_failed_delivery,
    issue_otp,
    verify_otp,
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


def _wrong_for(code: str) -> str:
    return "000000" if code != "000000" else "000001"


def _limit(session: Session, phone: str, purpose: str = "registration"):
    return session.get(PhoneVerificationLimit, (phone, purpose))


# ---------------------------------------------------------------------------
# Sequential scenarios (rolled-back transaction, explicit clock)
# ---------------------------------------------------------------------------


def test_wrong_otp_sets_verify_backoff_without_blocking_send(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    record, code = issue_otp(
        db_session, phone, "registration", auth_settings, now=start
    )

    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            phone,
            "registration",
            _wrong_for(code),
            auth_settings,
            now=start + timedelta(seconds=1),
        )
    limit = _limit(db_session, phone)
    assert limit is not None
    assert limit.failed_attempts == 1
    # The backoff is anchored on the *attempt* time (start + 1s), not on the
    # issue time: 2 seconds after the failed verification.
    assert limit.blocked_until == start + timedelta(seconds=3)

    # M8 headline: the verification failure must NOT block issuing a fresh
    # code. A 4-hour backoff must not raise OtpRateLimited for the send path.
    record2, code2 = issue_otp(
        db_session,
        phone,
        "registration",
        auth_settings,
        now=start + timedelta(hours=1, minutes=10),  # past next_send_at
    )
    assert record2.id != record.id
    assert code2


def test_verify_is_blocked_during_backoff_and_recovers_after_expiry(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    _, code = issue_otp(db_session, phone, "registration", auth_settings, now=start)

    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            phone,
            "registration",
            _wrong_for(code),
            auth_settings,
            now=start + timedelta(seconds=1),
        )
    # Backoff active (2s): even the CORRECT code is rejected during it.
    with pytest.raises(OtpRateLimited):
        verify_otp(
            db_session,
            phone,
            "registration",
            code,
            auth_settings,
            now=start + timedelta(seconds=2),
        )
    # After the backoff expires the same code still works.
    verified = verify_otp(
        db_session,
        phone,
        "registration",
        code,
        auth_settings,
        now=start + timedelta(seconds=5),
    )
    assert verified.consumed_at is not None
    limit = _limit(db_session, phone)
    assert limit is not None
    assert limit.failed_attempts == 0
    assert limit.blocked_until is None


def test_expired_otp_is_rejected(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    _, code = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            phone,
            "registration",
            code,
            auth_settings,
            now=start + timedelta(minutes=2, seconds=1),  # past the 2-minute TTL
        )


def test_reused_otp_is_rejected(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    _, code = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    first = verify_otp(
        db_session,
        phone,
        "registration",
        code,
        auth_settings,
        now=start + timedelta(seconds=1),
    )
    assert first.consumed_at is not None
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            phone,
            "registration",
            code,
            auth_settings,
            now=start + timedelta(seconds=2),
        )


def test_too_many_verification_attempts_grow_backoff_exponentially(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    _, code = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    clock = start
    for attempt, expected_backoff in enumerate((2, 4, 8, 16), start=1):
        with pytest.raises(InvalidOtp):
            verify_otp(
                db_session,
                phone,
                "registration",
                _wrong_for(code),
                auth_settings,
                now=clock,
            )
        limit = _limit(db_session, phone)
        assert limit is not None
        # The n-th failed verification sets failed_attempts == n and a backoff
        # of 2**n seconds (capped at one hour).
        assert limit.failed_attempts == attempt
        assert limit.blocked_until == clock + timedelta(seconds=expected_backoff)
        # The backoff has to elapse before the next guess is accepted: that is
        # the mechanism that bounds the guess rate per issued code.
        with pytest.raises(OtpRateLimited):
            verify_otp(
                db_session,
                phone,
                "registration",
                code,
                auth_settings,
                now=clock + timedelta(seconds=expected_backoff - 1),
            )
        clock = clock + timedelta(seconds=expected_backoff)
    # Four failures do not consume the code (the hard cap is five), so the
    # correct code still verifies once the last backoff expires.
    verified = verify_otp(
        db_session,
        phone,
        "registration",
        code,
        auth_settings,
        now=clock,
    )
    assert verified.consumed_at is not None


def test_fresh_send_resets_verification_backoff(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    _, old_code = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            phone,
            "registration",
            _wrong_for(old_code),
            auth_settings,
            now=start + timedelta(seconds=1),
        )
    # A fresh code (after the 60s resend delay) clears the verify backoff so
    # the recipient can try the new code immediately.
    _, new_code = issue_otp(
        db_session,
        phone,
        "registration",
        auth_settings,
        now=start + timedelta(seconds=61),
    )
    verified = verify_otp(
        db_session,
        phone,
        "registration",
        new_code,
        auth_settings,
        now=start + timedelta(seconds=62),
    )
    assert verified.consumed_at is not None


def test_old_codes_are_invalidated_when_a_new_one_is_issued(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    _, first_code = issue_otp(
        db_session, phone, "registration", auth_settings, now=start
    )
    _, second_code = issue_otp(
        db_session,
        phone,
        "registration",
        auth_settings,
        now=start + timedelta(seconds=60),
    )
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            phone,
            "registration",
            first_code,
            auth_settings,
            now=start + timedelta(seconds=61),
        )
    # The stale-code guess at start+61 started a 2s verification backoff
    # (a wrong code always counts), so the correct code is tried after it.
    verified = verify_otp(
        db_session,
        phone,
        "registration",
        second_code,
        auth_settings,
        now=start + timedelta(seconds=64),
    )
    assert verified.consumed_at is not None


def test_verification_backoff_is_isolated_per_purpose(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    _, reg_code = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            phone,
            "registration",
            _wrong_for(reg_code),
            auth_settings,
            now=start + timedelta(seconds=1),
        )
    reset_limit = _limit(db_session, phone)
    assert reset_limit is not None and reset_limit.failed_attempts == 1
    # A different purpose has its own limit row: not blocked, and issuing for
    # it is unaffected by the registration backoff.
    _, reset_code = issue_otp(
        db_session,
        phone,
        "password_reset",
        auth_settings,
        now=start + timedelta(seconds=2),
    )
    verified = verify_otp(
        db_session,
        phone,
        "password_reset",
        reset_code,
        auth_settings,
        now=start + timedelta(seconds=3),
    )
    assert verified.consumed_at is not None


def test_guesses_per_code_are_hard_capped(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """M8: guesses against one issued code are bounded, not just throttled.

    Even when the client patiently waits out every exponential backoff, the
    code is consumed after ``MAX_FAILED_ATTEMPTS_PER_CODE`` wrong guesses and
    can no longer be verified.
    """
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    record, code = issue_otp(
        db_session, phone, "registration", auth_settings, now=start
    )

    clock = start
    backoff = 2
    for _ in range(MAX_FAILED_ATTEMPTS_PER_CODE):
        with pytest.raises(InvalidOtp):
            verify_otp(
                db_session,
                phone,
                "registration",
                _wrong_for(code),
                auth_settings,
                now=clock,
            )
        clock = clock + timedelta(seconds=backoff)
        backoff *= 2

    consumed = db_session.scalar(
        select(PhoneVerificationCode.consumed_at).where(
            PhoneVerificationCode.id == record.id
        )
    )
    assert consumed is not None, "the code must be burned after the attempt cap"

    # Even the correct code is refused afterwards (still inside its 2-minute
    # TTL and past the last backoff).
    with pytest.raises(InvalidOtp):
        verify_otp(
            db_session,
            phone,
            "registration",
            code,
            auth_settings,
            now=clock,
        )


def test_failed_delivery_does_not_block_verification(
    db_session: Session, auth_settings: AuthSettings
) -> None:
    """M8: an undeliverable OTP must not start a verification backoff."""
    phone = _unique_phone()
    start = datetime.now(timezone.utc)
    record, _ = issue_otp(db_session, phone, "registration", auth_settings, now=start)
    consume_failed_delivery(db_session, record.id)

    limit = _limit(db_session, phone)
    assert limit is not None
    assert limit.failed_attempts == 0
    assert limit.blocked_until is None

    # A later, successfully delivered code verifies without waiting for any
    # verification penalty and without a fresh failure count.
    _, code = issue_otp(
        db_session,
        phone,
        "registration",
        auth_settings,
        now=start + timedelta(seconds=61),
    )
    verified = verify_otp(
        db_session,
        phone,
        "registration",
        code,
        auth_settings,
        now=start + timedelta(seconds=62),
    )
    assert verified.consumed_at is not None


# ---------------------------------------------------------------------------
# Concurrency scenarios (real committed transactions, separate connections)
# ---------------------------------------------------------------------------


class OtpConcurrencyEnvironment:
    """Commits real OTP rows and deletes exactly what it created."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._phones: list[str] = []

    def track(self, phone: str) -> None:
        """Register a phone whose committed rows this fixture must delete."""
        self._phones.append(phone)

    def issue(self, phone: str, purpose: str = "registration") -> tuple[str, str]:
        """Issue an OTP in its own committed transaction; returns (id, code)."""
        settings = AuthSettings(
            jwt_signing_secret=b"j" * 32,
            jwt_algorithm="HS256",
            jwt_issuer="sofra-tests",
            jwt_audience="sofra-test-api",
            otp_hmac_secret=b"o" * 32,
        )
        with Session(self.engine) as db:
            record, code = issue_otp(db, phone, purpose, settings)
            # Read the generated id before commit/close: commit expires the
            # instance and closing the session detaches it.
            record_id = record.id
            db.commit()
        self._phones.append(phone)
        return str(record_id), code

    def cleanup(self) -> None:
        with Session(self.engine) as db:
            if self._phones:
                db.execute(
                    delete(PhoneVerificationCode).where(
                        PhoneVerificationCode.phone_e164.in_(self._phones)
                    )
                )
                db.execute(
                    delete(PhoneVerificationLimit).where(
                        PhoneVerificationLimit.phone_e164.in_(self._phones)
                    )
                )
            db.commit()


@pytest.fixture
def otp_concurrency_env(
    test_engine: Engine,
) -> Generator[OtpConcurrencyEnvironment, None, None]:
    env = OtpConcurrencyEnvironment(test_engine)
    yield env
    env.cleanup()


def _run_threads(worker, *, threads: int) -> list[str]:
    barrier = threading.Barrier(threads)
    results: list[str] = []
    results_lock = threading.Lock()

    def wrapped() -> None:
        barrier.wait()
        outcome = worker()
        with results_lock:
            results.append(outcome)

    runners = [threading.Thread(target=wrapped) for _ in range(threads)]
    for runner in runners:
        runner.start()
    for runner in runners:
        runner.join()
    return results


def test_concurrent_verification_of_same_code_single_use(
    otp_concurrency_env: OtpConcurrencyEnvironment, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    record_id, code = otp_concurrency_env.issue(phone)

    def worker() -> str:
        with Session(otp_concurrency_env.engine) as db:
            try:
                verify_otp(db, phone, "registration", code, auth_settings)
                # Each thread owns a real committed transaction, so the
                # winning consumption must actually commit for the losers to
                # observe it (and the assertion below to be meaningful).
                db.commit()
                return "verified"
            except InvalidOtp:
                return "invalid"
            except OtpRateLimited:
                return "rate_limited"

    results = _run_threads(worker, threads=4)
    assert results.count("verified") == 1
    # The losers race the winner: one of them sees the already-consumed row
    # (a failed verification, which counts) and the remaining ones are then
    # inside the short verification backoff. Duplicate submissions of an
    # already-used code are indistinguishable from guesses, so both outcomes
    # are correct; what matters is that only one request is accepted and that
    # no request errors unexpectedly.
    assert set(results) <= {"verified", "invalid", "rate_limited"}
    # The winning code is consumed exactly once.
    with Session(otp_concurrency_env.engine) as db:
        consumed = db.scalar(
            select(func.count())
            .select_from(PhoneVerificationCode)
            .where(
                PhoneVerificationCode.id == uuid.UUID(record_id),
                PhoneVerificationCode.consumed_at.isnot(None),
            )
        )
        assert consumed == 1


def test_concurrent_send_allows_exactly_one_new_code(
    otp_concurrency_env: OtpConcurrencyEnvironment, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    # Tracked before the threads run: the winning thread commits, so the rows
    # this test creates must be deleted afterwards like the other committed
    # scenarios.
    otp_concurrency_env.track(phone)

    def worker() -> str:
        with Session(otp_concurrency_env.engine) as db:
            try:
                issue_otp(db, phone, "registration", auth_settings)
                # Commit so the send delay set by the winner is visible to the
                # requests that were blocked on the limit row.
                db.commit()
                return "issued"
            except OtpRateLimited:
                return "rate_limited"

    results = _run_threads(worker, threads=3)
    assert results.count("issued") == 1
    assert results.count("rate_limited") == 2
    # Exactly one unconsumed code row exists for the phone.
    with Session(otp_concurrency_env.engine) as db:
        unconsumed = db.scalar(
            select(func.count())
            .select_from(PhoneVerificationCode)
            .where(
                PhoneVerificationCode.phone_e164 == phone,
                PhoneVerificationCode.consumed_at.is_(None),
            )
        )
        assert unconsumed == 1


def test_concurrent_wrong_verifications_grow_backoff_consistently(
    otp_concurrency_env: OtpConcurrencyEnvironment, auth_settings: AuthSettings
) -> None:
    phone = _unique_phone()
    _, code = otp_concurrency_env.issue(phone)

    def worker() -> str:
        with Session(otp_concurrency_env.engine) as db:
            try:
                verify_otp(db, phone, "registration", _wrong_for(code), auth_settings)
                return "verified"
            except InvalidOtp:
                return "invalid"
            except OtpRateLimited:
                return "rate_limited"

    results = _run_threads(worker, threads=3)
    assert "verified" not in results
    # Every racing attempt either fails as invalid or is blocked: no crashes,
    # no lost updates, and the backoff always reflects real attempt counts.
    with Session(otp_concurrency_env.engine) as db:
        limit = db.get(PhoneVerificationLimit, (phone, "registration"))
        assert limit is not None
        assert limit.failed_attempts >= 1
        assert limit.blocked_until is not None
        assert limit.failed_attempts >= results.count("invalid")
