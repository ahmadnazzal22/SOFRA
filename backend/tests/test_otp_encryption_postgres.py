"""M-08 on PostgreSQL: OTP rows are ciphertext-only and fail closed.

The pure key-resolution tests live in ``test_otp_encryption_key.py``; this
module proves the persistence boundary against the disposable PostgreSQL
cluster: what is written, what happens with a wrong key, and that a missing key
writes nothing.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.authentication import TestOtpCode
from app.services.otp import TestOtpProvider

KEY = b"k" * 32
OTHER_KEY = b"z" * 32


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


def _phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


def _expires_at() -> datetime:
    return datetime.now(timezone.utc) + timedelta(minutes=2)


def test_stored_code_is_ciphertext_only(db_session: Session) -> None:
    phone = _phone()
    TestOtpProvider.store_otp(
        db_session, phone, "registration", "123456", _expires_at(), encryption_key=KEY
    )
    db_session.flush()

    stored = db_session.scalar(
        select(TestOtpCode.code).where(TestOtpCode.phone_e164 == phone)
    )
    assert stored is not None
    assert stored != "123456"
    assert "123456" not in stored
    retrieved = TestOtpProvider.retrieve_otp(
        db_session, phone, "registration", encryption_key=KEY
    )
    assert retrieved is not None
    assert retrieved[0] == "123456"


def test_unreadable_row_is_consumed_and_never_guessed(db_session: Session) -> None:
    phone = _phone()
    TestOtpProvider.store_otp(
        db_session, phone, "registration", "654321", _expires_at(), encryption_key=KEY
    )
    db_session.flush()

    assert (
        TestOtpProvider.retrieve_otp(
            db_session, phone, "registration", encryption_key=OTHER_KEY
        )
        is None
    )
    row = db_session.scalar(
        select(TestOtpCode).where(TestOtpCode.phone_e164 == phone)
    )
    assert row is not None and row.consumed_at is not None
    # The consumed row can never be verified, even with the right key.
    assert (
        TestOtpProvider.retrieve_otp(
            db_session, phone, "registration", encryption_key=KEY
        )
        is None
    )


def test_tampered_ciphertext_is_consumed(db_session: Session) -> None:
    phone = _phone()
    TestOtpProvider.store_otp(
        db_session, phone, "registration", "111222", _expires_at(), encryption_key=KEY
    )
    row = db_session.scalar(
        select(TestOtpCode).where(TestOtpCode.phone_e164 == phone)
    )
    assert row is not None
    row.code = "not-a-fernet-token"
    db_session.flush()

    assert (
        TestOtpProvider.retrieve_otp(
            db_session, phone, "registration", encryption_key=KEY
        )
        is None
    )
    db_session.refresh(row)
    assert row.consumed_at is not None


def test_missing_key_writes_no_row(db_session: Session) -> None:
    phone = _phone()
    with pytest.raises(ValueError):
        TestOtpProvider.store_otp(
            db_session,
            phone,
            "registration",
            "123456",
            _expires_at(),
            encryption_key=None,  # type: ignore[arg-type]
        )
    count = db_session.scalar(
        select(func.count())
        .select_from(TestOtpCode)
        .where(TestOtpCode.phone_e164 == phone)
    )
    assert count == 0
