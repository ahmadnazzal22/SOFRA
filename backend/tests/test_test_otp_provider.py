"""Tests for the DB-backed TestOtpProvider shared persistent OTP storage.

Covers store/retrieve/consume semantics, expiration, single active code per
purpose, and cross-session visibility (shared storage across backend
instances simulated by separate SQLAlchemy sessions).

M9: OTP codes are encrypted at rest in the ``test_otp_codes`` table using a
Fernet key derived from ``AUTH_OTP_ENCRYPTION_KEY``. The plaintext code is
never stored in the database and never logged.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models.authentication import TestOtpCode
from app.services.otp import TestOtpProvider


def _unique_phone() -> str:
    import uuid

    return f"+9627{uuid.uuid4().int % 10**9:09d}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _store_and_retrieve(
    session: Session, phone: str, purpose: str, code: str, ttl_minutes: int = 2
) -> datetime:
    expires_at = _now() + timedelta(minutes=ttl_minutes)
    TestOtpProvider.store_otp(session, phone, purpose, code, expires_at)
    session.flush()
    return expires_at


# ---------------------------------------------------------------------------
# Store / retrieve
# ---------------------------------------------------------------------------


def test_store_then_retrieve_returns_code_and_expiry(
    test_engine,
) -> None:
    phone = _unique_phone()
    purpose = "registration"
    code = "123456"
    with Session(test_engine) as session:
        expires_at = _store_and_retrieve(session, phone, purpose, code)
        session.commit()
        entry = TestOtpProvider.retrieve_otp(session, phone, purpose)
        assert entry is not None
        retrieved_code, retrieved_expires = entry
        assert retrieved_code == code
        assert retrieved_expires == expires_at


def test_retrieve_missing_returns_none(test_engine) -> None:
    with Session(test_engine) as session:
        entry = TestOtpProvider.retrieve_otp(session, "+962700000000", "registration")
        assert entry is None


# ---------------------------------------------------------------------------
# Expiration
# ---------------------------------------------------------------------------


def test_expired_otp_is_not_returned_and_is_marked_consumed(test_engine) -> None:
    phone = _unique_phone()
    purpose = "password_reset"
    code = "654321"
    with Session(test_engine) as session:
        _store_and_retrieve(session, phone, purpose, code, ttl_minutes=2)
        # Force expiry by backdating created_at via raw SQL so the row exists
        # but is already past its expires_at.
        session.execute(
            delete(TestOtpCode).where(
                TestOtpCode.phone_e164 == phone,
                TestOtpCode.purpose == purpose,
            )
        )
        session.add(
            TestOtpCode(
                phone_e164=phone,
                purpose=purpose,
                code=code,
                expires_at=_now() - timedelta(minutes=1),
                created_at=_now() - timedelta(minutes=2),
            )
        )
        session.commit()
    with Session(test_engine) as session:
        entry = TestOtpProvider.retrieve_otp(session, phone, purpose)
        assert entry is None
        # The expired row should now be marked consumed.
        stored = session.scalar(
            select(TestOtpCode).where(
                TestOtpCode.phone_e164 == phone,
                TestOtpCode.purpose == purpose,
            )
        )
        assert stored is not None
        assert stored.consumed_at is not None


# ---------------------------------------------------------------------------
# Consume (single-use)
# ---------------------------------------------------------------------------


def test_consume_otp_makes_it_unretrievable(test_engine) -> None:
    phone = _unique_phone()
    purpose = "phone_change"
    code = "111222"
    with Session(test_engine) as session:
        _store_and_retrieve(session, phone, purpose, code)
        session.commit()
    with Session(test_engine) as session:
        TestOtpProvider.consume_otp(session, phone, purpose)
        session.commit()
        entry = TestOtpProvider.retrieve_otp(session, phone, purpose)
        assert entry is None


def test_consume_nonexistent_otp_is_noop(test_engine) -> None:
    with Session(test_engine) as session:
        # Should not raise even though nothing is stored.
        TestOtpProvider.consume_otp(session, "+962700000000", "registration")
        session.commit()


# ---------------------------------------------------------------------------
# Single active code per purpose
# ---------------------------------------------------------------------------


def test_new_code_invalidates_prior_unconsumed_code(test_engine) -> None:
    phone = _unique_phone()
    purpose = "invitation_acceptance"
    old_code = "000001"
    new_code = "000002"
    with Session(test_engine) as session:
        _store_and_retrieve(session, phone, purpose, old_code)
        _store_and_retrieve(session, phone, purpose, new_code)
        session.commit()
    with Session(test_engine) as session:
        entry = TestOtpProvider.retrieve_otp(session, phone, purpose)
        assert entry is not None
        assert entry[0] == new_code
        # The old code row should be marked consumed.
        rows = session.scalars(
            select(TestOtpCode).where(
                TestOtpCode.phone_e164 == phone,
                TestOtpCode.purpose == purpose,
            )
        ).all()
        assert len(rows) == 1
        consumed = [r for r in rows if r.consumed_at is not None]
        assert len(consumed) == 0
        assert rows[0].code == new_code


# ---------------------------------------------------------------------------
# Cross-session visibility (shared storage)
# ---------------------------------------------------------------------------


def test_code_stored_in_one_session_visible_in_another(test_engine) -> None:
    phone = _unique_phone()
    purpose = "registration"
    code = "999999"
    with Session(test_engine) as session_a:
        _store_and_retrieve(session_a, phone, purpose, code)
        session_a.commit()
    with Session(test_engine) as session_b:
        entry = TestOtpProvider.retrieve_otp(session_b, phone, purpose)
        assert entry is not None
        assert entry[0] == code


def test_consume_in_one_session_affects_another(test_engine) -> None:
    phone = _unique_phone()
    purpose = "password_reset"
    code = "888888"
    with Session(test_engine) as session_a:
        _store_and_retrieve(session_a, phone, purpose, code)
        session_a.commit()
    with Session(test_engine) as session_b:
        TestOtpProvider.consume_otp(session_b, phone, purpose)
        session_b.commit()
    with Session(test_engine) as session_c:
        entry = TestOtpProvider.retrieve_otp(session_c, phone, purpose)
        assert entry is None


# ---------------------------------------------------------------------------
# Encryption at rest (M9)
# ---------------------------------------------------------------------------


def _encryption_key() -> bytes:
    return os.urandom(32)


def test_code_is_encrypted_at_rest(test_engine) -> None:
    """The stored ``code`` column must hold ciphertext, never plaintext."""
    phone = _unique_phone()
    purpose = "registration"
    code = "123456"
    key = _encryption_key()
    with Session(test_engine) as session:
        TestOtpProvider.store_otp(
            session, phone, purpose, code, _now() + timedelta(minutes=2),
            encryption_key=key,
        )
        session.commit()
        # Read the raw stored value: it must not equal the plaintext code.
        stored = session.scalar(
            select(TestOtpCode.code).where(
                TestOtpCode.phone_e164 == phone,
                TestOtpCode.purpose == purpose,
                TestOtpCode.consumed_at.is_(None),
            )
        )
        assert stored is not None
        assert stored != code
        assert len(stored) > 6  # Fernet ciphertext is longer than 6 digits
    # Retrieving with the same key returns the plaintext code.
    with Session(test_engine) as session:
        entry = TestOtpProvider.retrieve_otp(
            session, phone, purpose, encryption_key=key
        )
        assert entry is not None
        assert entry[0] == code


def test_decrypt_with_wrong_key_raises_invalid_token(test_engine) -> None:
    """Decrypting with a different key must fail, never return plaintext."""
    phone = _unique_phone()
    purpose = "phone_change"
    code = "654321"
    key_a = _encryption_key()
    key_b = _encryption_key()
    with Session(test_engine) as session:
        TestOtpProvider.store_otp(
            session, phone, purpose, code, _now() + timedelta(minutes=2),
            encryption_key=key_a,
        )
        session.commit()
    with Session(test_engine) as session:
        with pytest.raises(InvalidToken):
            TestOtpProvider.retrieve_otp(
                session, phone, purpose, encryption_key=key_b
            )


def test_store_retrieve_without_key_uses_plaintext(test_engine) -> None:
    """Backward compatibility: no key means plaintext storage and retrieval."""
    phone = _unique_phone()
    purpose = "invitation_acceptance"
    code = "111222"
    with Session(test_engine) as session:
        TestOtpProvider.store_otp(
            session, phone, purpose, code, _now() + timedelta(minutes=2)
        )
        session.commit()
        stored = session.scalar(
            select(TestOtpCode.code).where(
                TestOtpCode.phone_e164 == phone,
                TestOtpCode.purpose == purpose,
                TestOtpCode.consumed_at.is_(None),
            )
        )
        assert stored == code
    with Session(test_engine) as session:
        entry = TestOtpProvider.retrieve_otp(session, phone, purpose)
        assert entry is not None
        assert entry[0] == code


def test_concurrent_consume_is_atomic(test_engine) -> None:
    """Two concurrent consume attempts must result in exactly one consumption."""
    phone = _unique_phone()
    purpose = "registration"
    code = "999999"
    key = _encryption_key()
    results: list[str] = []
    lock = threading.Lock()
    barrier = threading.Barrier(2)

    # Seed one active code so the race has something to consume.
    with Session(test_engine) as session:
        TestOtpProvider.store_otp(
            session, phone, purpose, code, _now() + timedelta(minutes=2),
            encryption_key=key,
        )
        session.commit()

    def worker() -> None:
        barrier.wait()
        with Session(test_engine) as session:
            entry = TestOtpProvider.retrieve_otp(
                session, phone, purpose, encryption_key=key
            )
            if entry is None:
                outcome = "not_found"
            elif entry[0] != code:
                outcome = "wrong_code"
            else:
                TestOtpProvider.consume_otp(session, phone, purpose)
                session.commit()
                outcome = "consumed"
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count("consumed") == 1
    assert results.count("not_found") == 1
    # Only one row should exist and it must be consumed.
    with Session(test_engine) as session:
        rows = session.scalars(
            select(TestOtpCode).where(
                TestOtpCode.phone_e164 == phone,
                TestOtpCode.purpose == purpose,
            )
        ).all()
        assert len(rows) == 0  # consume_otp deletes the row


# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _clean_test_otp_codes(test_engine):
    """Delete test_otp_codes rows created by each test."""
    yield
    with Session(test_engine) as session:
        session.execute(delete(TestOtpCode))
        session.commit()
