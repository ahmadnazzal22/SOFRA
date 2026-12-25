"""Server-side idempotency for courier transitions (owner decision A2).

The client is not the guard: these tests exercise the server directly, including
two real connections racing the same key on a disposable cluster.
"""

from __future__ import annotations

import os
from collections.abc import Generator

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.delivery import OrderDelivery
from app.models.delivery_exceptions import (
    DeliveryFailure,
    DeliveryIdempotencyKey,
)
from app.models.identity import User
from app.models.orders import Order, OrderEvent
from app.scripts.seed_global_roles import seed_global_roles
from app.services import delivery_exceptions as exceptions
from app.services import delivery_tracking as tracking
from tests.test_delivery_tracking import (
    _fixture,
    _order,
    _ready_order,
    _role,
    _store_member,
    _user,
)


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


def _context(session: Session):
    branch, item, latitude, longitude = _fixture(session)
    customer = _user(session, _role(session, "customer"))
    staff = _store_member(session, branch.store_id)
    courier = _user(session, _role(session, "courier"))
    order = _order(
        session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(session, order, staff)
    tracking.assign_courier(session, staff, order.id, courier.id)
    return branch, item, latitude, longitude, customer, staff, courier, order


def _event_count(session: Session, order_id, event_type: str) -> int:
    return int(
        session.scalar(
            select(func.count(OrderEvent.id)).where(
                OrderEvent.order_id == order_id,
                OrderEvent.event_type == event_type,
            )
        )
        or 0
    )


def test_pickup_replay_with_the_same_key_applies_once(db_session: Session) -> None:
    _, _, _, _, _, _, courier, order = _context(db_session)
    first = tracking.pickup_order(
        db_session, courier, order.id, idempotency_key="pickup-key-0001"
    )
    assert first.state == "picked_up"
    assert first.idempotent_replay is False

    second = tracking.pickup_order(
        db_session, courier, order.id, idempotency_key="pickup-key-0001"
    )
    assert second.state == "picked_up"
    assert second.idempotent_replay is True
    assert _event_count(db_session, order.id, "courier_picked_up") == 1
    assert (
        db_session.scalar(
            select(func.count(DeliveryIdempotencyKey.id)).where(
                DeliveryIdempotencyKey.order_id == order.id
            )
        )
        == 1
    )


def test_complete_replay_with_the_same_key_applies_once(db_session: Session) -> None:
    _, _, _, _, _, _, courier, order = _context(db_session)
    tracking.pickup_order(db_session, courier, order.id, idempotency_key="pick-key")
    first = tracking.complete_delivery(
        db_session,
        courier,
        order.id,
        "Left at the door",
        idempotency_key="complete-key-0001",
    )
    assert first.state == "delivered"
    second = tracking.complete_delivery(
        db_session,
        courier,
        order.id,
        "Left at the door",
        idempotency_key="complete-key-0001",
    )
    assert second.state == "delivered"
    assert second.idempotent_replay is True
    assert _event_count(db_session, order.id, "delivery_completed") == 1


def test_same_key_with_a_different_payload_is_refused(db_session: Session) -> None:
    _, _, _, _, _, _, courier, order = _context(db_session)
    tracking.pickup_order(db_session, courier, order.id, idempotency_key="pick-key")
    tracking.complete_delivery(
        db_session,
        courier,
        order.id,
        "Left at the door",
        idempotency_key="complete-key-0002",
    )

    with pytest.raises(HTTPException) as conflict:
        tracking.complete_delivery(
            db_session,
            courier,
            order.id,
            "Handed to the customer",
            idempotency_key="complete-key-0002",
        )
    assert conflict.value.status_code == 409
    assert conflict.value.headers["X-Sofra-Reason"] == "idempotency_key_reused"


def test_a_different_key_does_not_unlock_an_invalid_transition(
    db_session: Session,
) -> None:
    _, _, _, _, _, _, courier, order = _context(db_session)
    tracking.pickup_order(db_session, courier, order.id, idempotency_key="pick-key")
    with pytest.raises(HTTPException) as conflict:
        # A fresh key for an already-picked-up delivery is still a state conflict.
        tracking.pickup_order(
            db_session, courier, order.id, idempotency_key="another-key-0002"
        )
    assert conflict.value.status_code == 409
    assert _event_count(db_session, order.id, "courier_picked_up") == 1

    # Completion keeps its state-based idempotency: a later call with a fresh
    # key answers the delivered state and never writes a second event.
    tracking.complete_delivery(db_session, courier, order.id, None)
    late = tracking.complete_delivery(
        db_session, courier, order.id, None, idempotency_key="late-key-0001"
    )
    assert late.state == "delivered"
    assert _event_count(db_session, order.id, "delivery_completed") == 1


def test_failure_replay_with_the_same_key_writes_one_row(db_session: Session) -> None:
    _, _, _, _, _, _, courier, order = _context(db_session)
    tracking.pickup_order(db_session, courier, order.id, idempotency_key="pick-key")

    first = exceptions.fail_delivery(
        db_session,
        courier,
        order.id,
        reason="customer_unreachable",
        note=None,
        idempotency_key="failed-key-0001",
    )
    assert first.state == "delivery_failed"
    second = exceptions.fail_delivery(
        db_session,
        courier,
        order.id,
        reason="customer_unreachable",
        note=None,
        idempotency_key="failed-key-0001",
    )
    assert second.idempotent_replay is True
    assert (
        db_session.scalar(
            select(func.count(DeliveryFailure.id)).where(
                DeliveryFailure.order_id == order.id
            )
        )
        == 1
    )
    assert _event_count(db_session, order.id, "delivery_failed") == 1


def test_malformed_key_is_rejected_before_any_mutation(
    db_session: Session,
) -> None:
    _, _, _, _, _, _, courier, order = _context(db_session)
    with pytest.raises(HTTPException) as failure:
        tracking.pickup_order(db_session, courier, order.id, idempotency_key="a b")
    assert failure.value.status_code == 422
    assert failure.value.headers["X-Sofra-Reason"] == "idempotency_key_invalid"
    delivery = db_session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert delivery is not None and delivery.state == "assigned"


def test_absent_key_keeps_the_previous_behaviour(db_session: Session) -> None:
    _, _, _, _, _, _, courier, order = _context(db_session)
    tracking.pickup_order(db_session, courier, order.id)
    tracking.complete_delivery(db_session, courier, order.id, None)
    # The delivery state machine is still the idempotency guarantee here.
    replay = tracking.complete_delivery(db_session, courier, order.id, None)
    assert replay.state == "delivered"
    assert _event_count(db_session, order.id, "delivery_completed") == 1
    assert (
        db_session.scalar(
            select(func.count(DeliveryIdempotencyKey.id)).where(
                DeliveryIdempotencyKey.order_id == order.id
            )
        )
        == 0
    )


def test_another_courier_cannot_replay_a_recorded_key(db_session: Session) -> None:
    _, _, _, _, _, _, courier, order = _context(db_session)
    tracking.pickup_order(db_session, courier, order.id, idempotency_key="shared-key")
    other = _user(db_session, _role(db_session, "courier"))
    with pytest.raises(HTTPException) as failure:
        tracking.complete_delivery(
            db_session, other, order.id, None, idempotency_key="shared-key"
        )
    assert failure.value.status_code == 403


# --------------------------------------------------------------------------
# Real concurrency: two connections, one key
# --------------------------------------------------------------------------


def test_concurrent_completion_with_one_key_transitions_once() -> None:
    """Two workers racing the same key must produce one transition.

    Runs on its own throwaway cluster so the fixture can be committed and two
    real transactions can race; nothing leaks into the shared test database.
    """
    from sqlalchemy import create_engine

    from tests.ephemeral_postgres import ephemeral_test_database

    with ephemeral_test_database() as database:
        engine = create_engine(
        database.test_url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
        },
    )
        try:
            _run_same_key_race(engine)
        finally:
            engine.dispose()


def _run_same_key_race(engine) -> None:
    import threading

    with Session(engine) as setup:
        seed_global_roles(setup)
        branch, item, latitude, longitude = _fixture(setup)
        customer = _user(setup, _role(setup, "customer"))
        staff = _store_member(setup, branch.store_id)
        courier = _user(setup, _role(setup, "courier"))
        order = _order(
            setup, customer, branch.id, item.id, float(latitude), float(longitude)
        )
        _ready_order(setup, order, staff)
        tracking.assign_courier(setup, staff, order.id, courier.id)
        tracking.pickup_order(setup, courier, order.id, idempotency_key="race-pick")
        setup.commit()
        order_id, courier_id = order.id, courier.id

    results: list[str] = []
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def _complete() -> None:
        with Session(engine) as session:
            actor = session.get(User, courier_id)
            assert actor is not None
            barrier.wait(timeout=10)
            try:
                payload = tracking.complete_delivery(
                    session,
                    actor,
                    order_id,
                    "Delivered",
                    idempotency_key="race-complete",
                )
                session.commit()
                outcome = "replay" if payload.idempotent_replay else "applied"
            except HTTPException as exc:
                session.rollback()
                outcome = str(exc.status_code)
            with lock:
                results.append(outcome)

    threads = [threading.Thread(target=_complete) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(results) == ["applied", "replay"], results
    with Session(engine) as verify:
        stored = verify.get(Order, order_id)
        assert stored is not None and stored.status == "delivered"
        events = verify.scalar(
            select(func.count(OrderEvent.id)).where(
                OrderEvent.order_id == order_id,
                OrderEvent.event_type == "delivery_completed",
            )
        )
        assert events == 1
        keys = verify.scalar(
            select(func.count(DeliveryIdempotencyKey.id)).where(
                DeliveryIdempotencyKey.order_id == order_id,
                DeliveryIdempotencyKey.operation == "complete",
            )
        )
        assert keys == 1
        delivery = verify.scalar(
            select(OrderDelivery).where(OrderDelivery.order_id == order_id)
        )
        assert delivery is not None and delivery.state == "delivered"
        assert delivery.delivered_at is not None

