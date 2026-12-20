"""Delivery-receipt reconciliation tests (no provider is contacted)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.models.authentication import (
    OtpDeliveryReceipt,
    PhoneVerificationCode,
    PhoneVerificationLimit,
)
from app.services.otp import DeliveryResult
from app.services.otp_providers import ProviderStatus
from app.services.otp_reconciliation import (
    poll_once,
    record_delivery_result,
    status_for_ack,
)


class FakeStatusProvider:
    def __init__(self, state: ProviderStatus | None) -> None:
        self.state = state
        self.requests: list[tuple[str, str]] = []

    def fetch_status(self, chat_id: str, message_id: str) -> ProviderStatus | None:
        self.requests.append((chat_id, message_id))
        return self.state


def _phone() -> str:
    return "+96279" + f"{uuid.uuid4().int % 10_000_000:07d}"


def _factory(engine: Engine) -> sessionmaker:
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture(autouse=True)
def _clean_receipts(test_engine: Engine):
    """Receipts from one test must not be polled by the next one."""

    with _factory(test_engine)() as session:
        session.execute(delete(OtpDeliveryReceipt))
        session.commit()
    yield


def _seed_code(
    session: Session,
    phone: str,
    *,
    now: datetime,
    consumed: bool = False,
    purpose: str = "registration",
) -> PhoneVerificationCode:
    code = PhoneVerificationCode(
        phone_e164=phone,
        purpose=purpose,
        channel="whatsapp",
        code_hmac="a" * 64,
        created_at=now,
        expires_at=now + timedelta(minutes=2),
        consumed_at=now if consumed else None,
    )
    session.add(code)
    session.flush()
    return code


def _seed_limit(
    session: Session,
    phone: str,
    *,
    now: datetime,
    sends: int = 1,
    purpose: str = "registration",
) -> PhoneVerificationLimit:
    limit = PhoneVerificationLimit(
        phone_e164=phone,
        purpose=purpose,
        window_started_at=now,
        sends_in_window=sends,
        next_send_at=now + timedelta(seconds=60),
    )
    session.add(limit)
    session.flush()
    return limit


def test_record_delivery_result_creates_pending_receipt(test_engine: Engine) -> None:
    factory = _factory(test_engine)
    now = datetime.now(timezone.utc)
    phone = _phone()
    with factory() as session:
        code = _seed_code(session, phone, now=now)
        result = DeliveryResult(
            channel="whatsapp",
            message_id="true_96279@c.us_ABC",
            ack=1,
            ack_name="SERVER",
            chat_id="96279@c.us",
            reconcilable=True,
        )
        receipt = record_delivery_result(session, code.id, result)
        assert receipt is not None
        session.commit()
        receipt_id = receipt.id

    with factory() as session:
        stored = session.get(OtpDeliveryReceipt, receipt_id)
        assert stored is not None
        assert stored.status == "pending"
        assert stored.ack == 1
        assert stored.provider_message_id == "true_96279@c.us_ABC"


def test_non_reconcilable_result_creates_no_receipt(test_engine: Engine) -> None:
    factory = _factory(test_engine)
    now = datetime.now(timezone.utc)
    with factory() as session:
        code = _seed_code(session, _phone(), now=now)
        assert (
            record_delivery_result(
                session,
                code.id,
                DeliveryResult(channel="sms", message_id=None),
            )
            is None
        )


def test_poll_marks_device_ack_as_delivered(test_engine: Engine) -> None:
    factory = _factory(test_engine)
    now = datetime.now(timezone.utc)
    phone = _phone()
    with factory() as session:
        code = _seed_code(session, phone, now=now)
        receipt = record_delivery_result(
            session,
            code.id,
            DeliveryResult(
                channel="whatsapp",
                message_id="msg-1",
                chat_id="96279@c.us",
                ack=1,
                ack_name="SERVER",
                reconcilable=True,
            ),
        )
        assert receipt is not None
        session.commit()
        receipt_id = receipt.id

    provider = FakeStatusProvider(ProviderStatus("msg-1", 2, "DEVICE"))
    report = poll_once(factory, provider=provider, now=now + timedelta(seconds=5))
    assert report.updated == 1
    assert report.failed == 0

    with factory() as session:
        stored = session.get(OtpDeliveryReceipt, receipt_id)
        assert stored is not None
        assert stored.status == "delivered"
        assert stored.ack == 2


def test_poll_marks_read_ack_as_terminal(test_engine: Engine) -> None:
    factory = _factory(test_engine)
    now = datetime.now(timezone.utc)
    phone = _phone()
    with factory() as session:
        code = _seed_code(session, phone, now=now)
        receipt = record_delivery_result(
            session,
            code.id,
            DeliveryResult(
                channel="whatsapp",
                message_id="msg-2",
                chat_id="96279@c.us",
                ack=1,
                reconcilable=True,
            ),
        )
        assert receipt is not None
        session.commit()
        receipt_id = receipt.id

    poll_once(
        factory,
        provider=FakeStatusProvider(ProviderStatus("msg-2", 3, "READ")),
        now=now + timedelta(seconds=5),
    )
    provider = FakeStatusProvider(ProviderStatus("msg-2", 4, "PLAYED"))
    report = poll_once(factory, provider=provider, now=now + timedelta(seconds=10))
    # READ is terminal: a later poll must not visit it again.
    assert report.checked == 0
    with factory() as session:
        stored = session.get(OtpDeliveryReceipt, receipt_id)
        assert stored is not None
        assert stored.status == "read"


def test_failed_ack_invalidates_newest_code_and_refunds_quota(
    test_engine: Engine,
) -> None:
    factory = _factory(test_engine)
    now = datetime.now(timezone.utc)
    phone = _phone()
    with factory() as session:
        limit = _seed_limit(session, phone, now=now, sends=2)
        code = _seed_code(session, phone, now=now)
        receipt = record_delivery_result(
            session,
            code.id,
            DeliveryResult(
                channel="whatsapp",
                message_id="msg-3",
                chat_id="96279@c.us",
                ack=1,
                reconcilable=True,
            ),
        )
        assert receipt is not None
        session.commit()
        code_id = code.id
        receipt_id = receipt.id

    report = poll_once(
        factory,
        provider=FakeStatusProvider(ProviderStatus("msg-3", -1, "ERROR")),
        now=now + timedelta(seconds=5),
    )
    assert report.failed == 1

    with factory() as session:
        stored = session.get(OtpDeliveryReceipt, receipt_id)
        assert stored is not None
        assert stored.status == "failed"
        code = session.get(PhoneVerificationCode, code_id)
        assert code is not None
        assert code.consumed_at is not None
        limit = session.scalar(
            select(PhoneVerificationLimit).where(
                PhoneVerificationLimit.phone_e164 == phone
            )
        )
        assert limit is not None
        assert limit.sends_in_window == 1
        assert limit.next_send_at == now + timedelta(seconds=5)


def test_failed_ack_does_not_touch_a_superseded_code(test_engine: Engine) -> None:
    factory = _factory(test_engine)
    now = datetime.now(timezone.utc)
    phone = _phone()
    with factory() as session:
        limit = _seed_limit(session, phone, now=now, sends=2)
        older = _seed_code(session, phone, now=now - timedelta(seconds=70))
        # Issuing a newer code consumes the older one.
        older.consumed_at = now
        _seed_code(session, phone, now=now)
        receipt = record_delivery_result(
            session,
            older.id,
            DeliveryResult(
                channel="whatsapp",
                message_id="msg-4",
                chat_id="96279@c.us",
                ack=1,
                reconcilable=True,
            ),
        )
        assert receipt is not None
        session.commit()
        older_id = older.id

    poll_once(
        factory,
        provider=FakeStatusProvider(ProviderStatus("msg-4", -1, "ERROR")),
        now=now + timedelta(seconds=5),
    )

    with factory() as session:
        code = session.get(PhoneVerificationCode, older_id)
        assert code is not None
        # Consumed_at is unchanged (still the original consumption moment).
        assert code.consumed_at == now
        limit = session.scalar(
            select(PhoneVerificationLimit).where(
                PhoneVerificationLimit.phone_e164 == phone
            )
        )
        assert limit is not None
        assert limit.sends_in_window == 2


def test_failed_ack_does_not_refund_a_verified_code(test_engine: Engine) -> None:
    factory = _factory(test_engine)
    now = datetime.now(timezone.utc)
    phone = _phone()
    with factory() as session:
        limit = _seed_limit(session, phone, now=now, sends=1)
        code = _seed_code(session, phone, now=now, consumed=True)
        receipt = record_delivery_result(
            session,
            code.id,
            DeliveryResult(
                channel="whatsapp",
                message_id="msg-5",
                chat_id="96279@c.us",
                ack=1,
                reconcilable=True,
            ),
        )
        assert receipt is not None
        session.commit()
        code_id = code.id

    poll_once(
        factory,
        provider=FakeStatusProvider(ProviderStatus("msg-5", -1, "ERROR")),
        now=now + timedelta(seconds=5),
    )

    with factory() as session:
        code = session.get(PhoneVerificationCode, code_id)
        assert code is not None
        assert code.consumed_at == now
        limit = session.scalar(
            select(PhoneVerificationLimit).where(
                PhoneVerificationLimit.phone_e164 == phone
            )
        )
        assert limit is not None
        assert limit.sends_in_window == 1


def test_unfindable_receipt_ages_out_to_unknown(test_engine: Engine) -> None:
    factory = _factory(test_engine)
    now = datetime.now(timezone.utc)
    phone = _phone()
    with factory() as session:
        code = _seed_code(session, phone, now=now)
        receipt = record_delivery_result(
            session,
            code.id,
            DeliveryResult(
                channel="whatsapp",
                message_id="msg-6",
                chat_id="96279@c.us",
                ack=1,
                reconcilable=True,
            ),
        )
        assert receipt is not None
        session.commit()
        receipt_id = receipt.id

    poll_once(
        factory,
        provider=FakeStatusProvider(None),
        now=now + timedelta(seconds=60),
        max_age_seconds=30,
    )

    with factory() as session:
        stored = session.get(OtpDeliveryReceipt, receipt_id)
        assert stored is not None
        assert stored.status == "unknown"


def test_status_for_ack_mapping() -> None:
    assert status_for_ack(-1, "ERROR") == "failed"
    assert status_for_ack(0, "PENDING") == "pending"
    assert status_for_ack(1, "SERVER") == "pending"
    assert status_for_ack(2, "DEVICE") == "delivered"
    assert status_for_ack(3, "READ") == "read"
    assert status_for_ack(4, "PLAYED") == "read"
    assert status_for_ack(None, None) == "pending"
