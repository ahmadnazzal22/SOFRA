"""Transactional outbox: A–H evidence.

A. rollback removes the order and its outbox row;
B. commit keeps both;
C. an unprocessed row survives and is sent later by the worker;
D. two concurrent workers never send the same row;
E. a provider failure retries with backoff and no duplicate rows;
F. a worker that died mid-send is recovered after the lock expires;
G. the same event enqueued twice yields one row;
H. no notification exists for a rolled-back order (and none is created when the
   order is rejected before insert).

The outbox lives in PostgreSQL and every test runs on the disposable
``sofra_test`` cluster.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.notifications import NotificationOutbox
from app.scripts.seed_global_roles import seed_global_roles
from app.services import notification_outbox as outbox
from app.services import whatsapp_notifications
from tests.test_delivery_tracking import _fixture, _order, _role, _user


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        assert session.scalar(text("SELECT current_database()")) == "sofra_test"
        seed_global_roles(session)
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


class RecordingProvider:
    def __init__(
        self, results: list[tuple[bool, str | None, str | None]] | None = None
    ) -> None:
        self.calls: list[str] = []
        self.results = list(results or [])
        self._lock = threading.Lock()
        self.delay = 0.0

    def is_enabled(self) -> bool:
        return True

    def send(self, row) -> tuple[bool, str | None, str | None]:
        with self._lock:
            self.calls.append(row.dedupe_key)
            index = len(self.calls)
        if self.delay:
            import time

            time.sleep(self.delay)
        if self.results:
            return self.results.pop(0)
        return (True, f"provider-{index}", None)


@pytest.fixture
def provider(monkeypatch) -> RecordingProvider:
    fake = RecordingProvider()
    monkeypatch.setitem(
        outbox.PROVIDERS, "whatsapp", outbox.Provider(fake.is_enabled, fake.send)
    )
    return fake


def _rows(session: Session) -> list[NotificationOutbox]:
    session.expire_all()
    return list(
        session.scalars(
            select(NotificationOutbox).order_by(NotificationOutbox.created_at)
        ).all()
    )


def _create_order(session: Session):
    branch, item, latitude, longitude = _fixture(session)
    customer = _user(session, _role(session, "customer"))
    order = _order(
        session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    return customer, order


# ------------------------------------------------------------------ A / B / H
def test_a_rollback_removes_the_order_and_its_outbox_row(
    db_session: Session, provider: RecordingProvider
) -> None:
    _create_order(db_session)
    assert len(_rows(db_session)) == 1

    db_session.rollback()

    assert _rows(db_session) == []


def test_b_commit_keeps_the_order_and_its_outbox_row(
    db_session: Session, provider: RecordingProvider
) -> None:
    _customer, order = _create_order(db_session)
    db_session.commit()

    rows = _rows(db_session)
    assert len(rows) == 1
    row = rows[0]
    assert row.status == "pending"
    assert row.attempts == 0
    assert row.dedupe_key == f"order-created:{order.id}"
    assert row.order_id == order.id
    assert row.channel == "whatsapp"
    # The recipient is the delivery destination only; the payload carries no
    # phone number or secret.
    assert "@" not in str(row.payload)
    assert "+962" not in str(row.payload)


def test_h_failed_creation_never_creates_an_outbox_row(
    db_session: Session, provider: RecordingProvider
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    from app.models.catalog import BranchItem

    branch_item = db_session.scalar(
        select(BranchItem).where(
            BranchItem.branch_id == branch.id, BranchItem.item_id == item.id
        )
    )
    assert branch_item is not None
    branch_item.is_available = False
    db_session.flush()

    with pytest.raises(HTTPException):
        _order(
            db_session,
            customer,
            branch.id,
            item.id,
            float(latitude),
            float(longitude),
        )
    db_session.commit()
    assert _rows(db_session) == []


def test_order_fails_if_its_notification_intent_cannot_be_written(
    db_session: Session, monkeypatch
) -> None:
    """The order must not commit without its notification intent."""

    def _boom(*args, **kwargs):
        raise RuntimeError("outbox unavailable")

    monkeypatch.setattr(whatsapp_notifications, "enqueue_notification", _boom)
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    with pytest.raises(RuntimeError, match="outbox unavailable"):
        _order(
            db_session,
            customer,
            branch.id,
            item.id,
            float(latitude),
            float(longitude),
        )
    db_session.rollback()
    assert _rows(db_session) == []


# ---------------------------------------------------------------------- C / E
def test_c_unprocessed_row_is_sent_by_the_worker_later(
    db_session: Session, provider: RecordingProvider
) -> None:
    _customer, order = _create_order(db_session)
    db_session.commit()
    # Nothing was sent at creation time; the row is the durable intent.
    assert provider.calls == []
    assert _rows(db_session)[0].status == "pending"

    counts = outbox.process_notifications(db_session, channels=["whatsapp"])
    db_session.commit()

    assert counts["sent"] == 1
    assert provider.calls == [f"order-created:{order.id}"]
    row = _rows(db_session)[0]
    assert row.status == "sent"
    assert row.sent_at is not None
    assert row.provider_message_id == "provider-1"


def test_e_provider_failure_retries_with_backoff_and_no_duplicate_row(
    db_session: Session, monkeypatch
) -> None:
    fake = RecordingProvider([(False, None, "provider down")])
    monkeypatch.setitem(
        outbox.PROVIDERS, "whatsapp", outbox.Provider(fake.is_enabled, fake.send)
    )
    _create_order(db_session)
    db_session.commit()

    counts = outbox.process_notifications(db_session, channels=["whatsapp"])
    db_session.commit()
    assert counts["retry"] == 1
    row = _rows(db_session)[0]
    assert row.status == "pending"
    assert row.attempts == 1
    assert row.last_error == "provider down"
    assert row.next_attempt_at > datetime.now(timezone.utc)

    # Not due yet: the backoff protects the provider.
    assert outbox.process_notifications(db_session, channels=["whatsapp"]) == {
        "sent": 0,
        "retry": 0,
        "failed": 0,
        "skipped": 0,
    }

    row = _rows(db_session)[0]
    row.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    fake.results.append((True, "provider-late", None))

    counts = outbox.process_notifications(db_session, channels=["whatsapp"])
    db_session.commit()
    assert counts["sent"] == 1
    rows = _rows(db_session)
    assert len(rows) == 1
    assert rows[0].status == "sent"
    assert rows[0].attempts == 2
    assert len(fake.calls) == 2


def test_e_max_attempts_moves_the_row_to_dead_letter(
    db_session: Session, monkeypatch
) -> None:
    fake = RecordingProvider([(False, None, "still down")] * outbox.MAX_ATTEMPTS)
    monkeypatch.setitem(
        outbox.PROVIDERS, "whatsapp", outbox.Provider(fake.is_enabled, fake.send)
    )
    _create_order(db_session)
    db_session.commit()

    for _ in range(outbox.MAX_ATTEMPTS):
        row = _rows(db_session)[0]
        row.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db_session.commit()
        outbox.process_notifications(db_session, channels=["whatsapp"])
        db_session.commit()

    rows = _rows(db_session)
    assert len(rows) == 1
    assert rows[0].status == "failed"
    assert rows[0].attempts == outbox.MAX_ATTEMPTS


# ---------------------------------------------------------------------- F / D
def test_f_stuck_processing_row_is_recovered_after_the_lock_expires(
    db_session: Session, provider: RecordingProvider
) -> None:
    _customer, order = _create_order(db_session)
    db_session.commit()

    claimed = outbox.claim_notifications(db_session, worker_id="dead-worker")
    assert len(claimed) == 1
    # Simulate the worker dying after committing the claim.
    db_session.commit()

    stuck = _rows(db_session)[0]
    assert stuck.status == "processing"
    assert stuck.locked_by == "dead-worker"
    # Still locked: another worker must not take it yet.
    assert outbox.claim_notifications(db_session, worker_id="other") == []

    stuck.locked_at = datetime.now(timezone.utc) - outbox.LOCK_TIMEOUT - timedelta(
        seconds=1
    )
    db_session.commit()

    counts = outbox.process_notifications(db_session, worker_id="other")
    db_session.commit()
    assert counts["sent"] == 1
    row = _rows(db_session)[0]
    assert row.status == "sent"
    assert provider.calls == [f"order-created:{order.id}"]
    # attempts counts the dead worker's claim plus this send.
    assert row.attempts == 2


def test_d_two_workers_never_send_the_same_row(monkeypatch) -> None:
    """Two real connections commit their claims independently."""
    from sqlalchemy import create_engine

    from tests.ephemeral_postgres import ephemeral_test_database

    fake = RecordingProvider()
    fake.delay = 0.2
    monkeypatch.setitem(
        outbox.PROVIDERS, "whatsapp", outbox.Provider(fake.is_enabled, fake.send)
    )

    with ephemeral_test_database() as database:
        engine = create_engine(
        database.test_url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
        },
    )
        try:
            with Session(engine) as setup:
                seed_global_roles(setup)
                _create_order(setup)
                setup.commit()

            results: list[dict[str, int]] = []
            barrier = threading.Barrier(2)

            def _run(tag: str) -> None:
                with Session(engine) as session:
                    barrier.wait(timeout=10)
                    counts = outbox.process_notifications(
                        session, channels=["whatsapp"], worker_id=tag
                    )
                    session.commit()
                    results.append(counts)

            threads = [
                threading.Thread(target=_run, args=(f"w{index}",)) for index in range(2)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)

            assert len(fake.calls) == 1, fake.calls
            assert sum(counts["sent"] for counts in results) == 1
            with Session(engine) as verify:
                rows = verify.scalars(select(NotificationOutbox)).all()
                assert len(rows) == 1
                assert rows[0].status == "sent"
                assert rows[0].attempts == 1
        finally:
            engine.dispose()


# ------------------------------------------------------------------------ G
def test_g_same_event_twice_yields_one_row(db_session: Session) -> None:
    first = outbox.enqueue_notification(
        db_session,
        channel="whatsapp",
        event_type="order_status_update",
        destination="+962790000000",
        dedupe_key="dedupe:same",
        payload={"status": "ready"},
    )
    second = outbox.enqueue_notification(
        db_session,
        channel="whatsapp",
        event_type="order_status_update",
        destination="+962790000000",
        dedupe_key="dedupe:same",
        payload={"status": "ready"},
    )
    assert first.id == second.id
    assert len(_rows(db_session)) == 1


# ------------------------------------------------------------- channel isolation
def test_channel_failure_does_not_block_the_other_channel(
    db_session: Session, monkeypatch
) -> None:
    push_fake = RecordingProvider()
    monkeypatch.setitem(
        outbox.PROVIDERS, "push", outbox.Provider(push_fake.is_enabled, push_fake.send)
    )
    monkeypatch.setitem(
        outbox.PROVIDERS,
        "whatsapp",
        outbox.Provider(lambda: False, lambda row: (False, None, "disabled")),
    )
    _customer, order = _create_order(db_session)
    outbox.enqueue_notification(
        db_session,
        channel="push",
        event_type="order_status_update",
        destination="device-token-1",
        dedupe_key=f"push:{order.id}:ready",
        payload={"status": "ready"},
        order_id=order.id,
    )
    db_session.commit()

    counts = outbox.process_notifications(db_session)
    db_session.commit()
    assert counts["sent"] == 1
    assert push_fake.calls == [f"push:{order.id}:ready"]
    by_channel = {row.channel: row.status for row in _rows(db_session)}
    assert by_channel == {"whatsapp": "pending", "push": "sent"}
