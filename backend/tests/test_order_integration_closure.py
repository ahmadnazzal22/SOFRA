"""Order integration closure: durable notifications, courier acceptance, limits.

The notification assertions read the PostgreSQL outbox (the SQLite queue is no
longer used by the order flow). Every test runs on the disposable ``sofra_test``
cluster inside a transaction that is rolled back at teardown.
"""

from __future__ import annotations

import os
import threading
import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.models.identity import User
from app.models.notifications import NotificationOutbox
from app.models.orders import Order, OrderEvent
from app.schemas.delivery_tracking import CourierLocationRequest
from app.schemas.orders import OrderCreateRequest, OrderItemCreateRequest
from app.scripts.seed_global_roles import seed_global_roles
from app.services import delivery_tracking as tracking
from app.services import rate_limit
from app.services.finance.policy import InvalidState
from app.services.finance.service import FinanceService
from app.services.orders import create_order, quote_order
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


def _notification_keys(session: Session) -> list[str]:
    session.expire_all()
    return list(
        session.scalars(
            select(NotificationOutbox.dedupe_key).order_by(
                NotificationOutbox.created_at, NotificationOutbox.dedupe_key
            )
        ).all()
    )


def _make_order(session: Session, branch, item, latitude, longitude):
    customer = _user(session, _role(session, "customer"))
    order = _order(session, customer, branch.id, item.id, latitude, longitude)
    return customer, order


# ------------------------------------------------------------------ notifications
def test_notification_intent_is_part_of_the_order_transaction(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    _customer, order = _make_order(
        db_session, branch, item, float(latitude), float(longitude)
    )

    # Written by the service inside the transaction, before any commit.
    assert _notification_keys(db_session) == [f"order-created:{order.id}"]

    db_session.rollback()
    assert _notification_keys(db_session) == []
    assert db_session.scalar(select(func.count(Order.id))) == 0


def test_every_order_lifecycle_step_writes_one_distinct_intent(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    _customer, order = _make_order(
        db_session, branch, item, float(latitude), float(longitude)
    )
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    db_session.commit()

    _ready_order(db_session, order, staff)
    db_session.commit()
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    tracking.accept_delivery(db_session, courier, order.id)
    tracking.pickup_order(db_session, courier, order.id)
    db_session.commit()
    tracking.complete_delivery(db_session, courier, order.id, "تم التسليم")
    db_session.commit()

    keys = _notification_keys(db_session)
    assert len(keys) == len(set(keys)), keys
    assert set(keys) == {
        f"order-created:{order.id}",
        f"order-status:{order.id}:accepted",
        f"order-status:{order.id}:preparing",
        f"order-status:{order.id}:ready",
        f"order-status:{order.id}:out_for_delivery",
        f"order-status:{order.id}:delivered",
    }


def test_replayed_request_does_not_write_a_second_intent(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    payload = OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
        delivery_address="same request",
        latitude=float(latitude),
        longitude=float(longitude),
    )
    key = f"replay:{uuid.uuid4()}"
    first = create_order(db_session, customer, payload, key)
    second = create_order(db_session, customer, payload, key)
    assert first.id == second.id
    assert _notification_keys(db_session) == [f"order-created:{first.id}"]


# ---------------------------------------------------------------------- courier
def test_courier_acceptance_is_recorded_and_idempotent(db_session: Session) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    other_courier = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)

    accepted = tracking.accept_delivery(db_session, courier, order.id)
    assert accepted.accepted_at is not None
    again = tracking.accept_delivery(db_session, courier, order.id)
    assert again.accepted_at == accepted.accepted_at

    with pytest.raises(HTTPException) as stranger:
        tracking.accept_delivery(db_session, other_courier, order.id)
    assert stranger.value.status_code == 403

    delivered = tracking.pickup_order(db_session, courier, order.id)
    assert delivered.state == "picked_up"
    with pytest.raises(HTTPException) as too_late:
        tracking.accept_delivery(db_session, courier, order.id)
    assert too_late.value.status_code == 409

    audit = db_session.scalars(
        select(OrderEvent.event_type).where(OrderEvent.order_id == order.id)
    ).all()
    assert "courier_accepted" in list(audit)


def test_reassignment_clears_the_previous_acceptance(db_session: Session) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    replacement = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    tracking.accept_delivery(db_session, courier, order.id)

    reassigned = tracking.assign_courier(db_session, staff, order.id, replacement.id)
    assert reassigned.accepted_at is None
    assert reassigned.courier.id == replacement.id

    with pytest.raises(HTTPException) as old_courier:
        tracking.pickup_order(db_session, courier, order.id)
    assert old_courier.value.status_code == 403

    accepted = tracking.accept_delivery(db_session, replacement, order.id)
    assert accepted.accepted_at is not None


def test_courier_listing_is_scoped_to_the_assigned_courier(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    other_courier = _user(db_session, _role(db_session, "courier"))
    lat, lon = float(latitude), float(longitude)

    first = _order(db_session, customer, branch.id, item.id, lat, lon)
    second = _order(db_session, customer, branch.id, item.id, lat, lon)
    _ready_order(db_session, first, staff)
    _ready_order(db_session, second, staff)
    tracking.assign_courier(db_session, staff, first.id, courier.id)
    tracking.assign_courier(db_session, staff, second.id, other_courier.id)

    listed = tracking.list_courier_deliveries(db_session, courier)
    assert [delivery.order_id for delivery in listed] == [first.id]
    assert listed[0].delivery_address
    assert listed[0].delivery_latitude is not None
    assert listed[0].total is not None
    assert listed[0].item_count == 1

    with pytest.raises(HTTPException) as customer_denied:
        tracking.list_courier_deliveries(db_session, customer)
    assert customer_denied.value.status_code == 403

    tracking.accept_delivery(db_session, courier, first.id)
    tracking.pickup_order(db_session, courier, first.id)
    assert [
        delivery.order_id
        for delivery in tracking.list_courier_deliveries(db_session, courier)
    ] == [first.id]

    tracking.complete_delivery(db_session, courier, first.id, None)
    assert tracking.list_courier_deliveries(db_session, courier) == []


def test_delivery_history_parameter_is_honoured(db_session: Session) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    lat, lon = float(latitude), float(longitude)
    order = _order(db_session, customer, branch.id, item.id, lat, lon)
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)

    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(latitude=lat, longitude=lon),
    )
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(latitude=lat + 0.001, longitude=lon),
    )

    one = tracking.get_delivery(db_session, customer, order.id, history=1)
    two = tracking.get_delivery(db_session, customer, order.id, history=2)
    assert len(one.pings) == 1
    assert len(two.pings) == 2


def test_concurrent_acceptance_and_reassignment_leave_one_owner() -> None:
    """A courier accepting while the store reassigns cannot leave a stale owner."""

    with _ephemeral_engine() as engine:
        with Session(engine) as setup:
            seed_global_roles(setup)
            branch, item, latitude, longitude = _fixture(setup)
            customer = _user(setup, _role(setup, "customer"))
            staff = _store_member(setup, branch.store_id)
            courier = _user(setup, _role(setup, "courier"))
            replacement = _user(setup, _role(setup, "courier"))
            order = _order(
                setup, customer, branch.id, item.id, float(latitude), float(longitude)
            )
            _ready_order(setup, order, staff)
            tracking.assign_courier(setup, staff, order.id, courier.id)
            setup.commit()
            order_id, staff_id, courier_id, replacement_id = (
                order.id,
                staff.id,
                courier.id,
                replacement.id,
            )

        barrier = threading.Barrier(2)
        outcomes: dict[str, str] = {}

        def _accept() -> None:
            with Session(engine) as session:
                actor = session.get(User, courier_id)
                barrier.wait(timeout=10)
                try:
                    tracking.accept_delivery(session, actor, order_id)
                    session.commit()
                    outcomes["accept"] = "ok"
                except HTTPException as exc:
                    session.rollback()
                    outcomes["accept"] = str(exc.status_code)

        def _reassign() -> None:
            with Session(engine) as session:
                actor = session.get(User, staff_id)
                barrier.wait(timeout=10)
                try:
                    tracking.assign_courier(session, actor, order_id, replacement_id)
                    session.commit()
                    outcomes["reassign"] = "ok"
                except HTTPException as exc:
                    session.rollback()
                    outcomes["reassign"] = str(exc.status_code)

        threads = [
            threading.Thread(target=_accept),
            threading.Thread(target=_reassign),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        from app.models.delivery import OrderDelivery

        with Session(engine) as verify:
            delivery = verify.scalar(
                select(OrderDelivery).where(OrderDelivery.order_id == order_id)
            )
            assert delivery is not None
            # Whatever the interleaving, the acceptance can only belong to the
            # courier who currently owns the delivery.
            assert delivery.accepted_by_user_id in {None, delivery.courier_id}
            if delivery.accepted_by_user_id is not None:
                assert delivery.accepted_by_user_id == delivery.courier_id


def _ephemeral_engine():
    from contextlib import contextmanager

    from tests.ephemeral_postgres import ephemeral_test_database

    @contextmanager
    def _manager():
        with ephemeral_test_database() as database:
            engine = create_engine(
        database.test_url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
        },
    )
            try:
                yield engine
            finally:
                engine.dispose()

    return _manager()


# ----------------------------------------------------------------- order guards
def test_temporary_closure_blocks_quote_and_order_consistently(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    lat, lon = float(latitude), float(longitude)
    payload = OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
        delivery_address="إغلاق مؤقت",
        latitude=lat,
        longitude=lon,
    )
    assert quote_order(db_session, customer, payload).total > 0

    branch.temporarily_closed_until = datetime.now(timezone.utc) + timedelta(hours=1)
    branch.temporary_closure_reason = "Closure integration test"
    db_session.flush()

    with pytest.raises(HTTPException) as quote_denied:
        quote_order(db_session, customer, payload)
    assert quote_denied.value.status_code == 409
    assert "closed" in str(quote_denied.value.detail)

    with pytest.raises(HTTPException) as order_denied:
        _order(db_session, customer, branch.id, item.id, lat, lon)
    assert order_denied.value.status_code == 409
    assert (
        db_session.scalar(select(Order).where(Order.customer_id == customer.id))
        is None
    )


def test_delivery_outside_the_branch_radius_is_refused(db_session: Session) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    payload = OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
        delivery_address="خارج النطاق",
        latitude=float(latitude) + 0.5,
        longitude=float(longitude),
    )

    with pytest.raises(HTTPException) as quote_denied:
        quote_order(db_session, customer, payload)
    assert quote_denied.value.status_code == 409

    with pytest.raises(HTTPException) as order_denied:
        _order(
            db_session,
            customer,
            branch.id,
            item.id,
            float(latitude) + 0.5,
            float(longitude),
        )
    assert order_denied.value.status_code == 409
    assert (
        db_session.scalar(select(Order).where(Order.customer_id == customer.id))
        is None
    )


def test_moving_the_delivery_point_after_quoting_invalidates_the_quote(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    lat, lon = float(latitude), float(longitude)
    original = OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
        delivery_address="نقطة أولى",
        latitude=lat,
        longitude=lon,
    )
    quote = quote_order(db_session, customer, original)
    assert quote.quote_fingerprint

    moved = OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
        delivery_address="نقطة ثانية",
        latitude=lat + 0.001,
        longitude=lon,
    )
    with pytest.raises(HTTPException) as stale:
        create_order(
            db_session,
            customer,
            moved,
            f"move:{uuid.uuid4()}",
            quote_fingerprint=quote.quote_fingerprint,
        )
    assert stale.value.status_code == 409

    fresh = create_order(db_session, customer, moved, f"move:{uuid.uuid4()}")
    assert fresh.delivery_distance_m is not None
    assert fresh.delivery_distance_m != quote.delivery_distance_m


def test_online_payment_is_refused_for_a_closed_order(
    db_session: Session, monkeypatch
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    branch, item, latitude, longitude = _fixture(db_session)
    _customer, order = _make_order(
        db_session, branch, item, float(latitude), float(longitude)
    )
    service = FinanceService(db_session, "integration-closure")

    intent = service.create_payment_intent(
        order_id=order.id,
        idempotency_key=f"pay:{uuid.uuid4()}",
        method="online",
        provider_code="test",
    )
    assert intent.amount == order.total

    other = _order(
        db_session,
        _user(db_session, _role(db_session, "customer")),
        branch.id,
        item.id,
        float(latitude),
        float(longitude),
    )
    other_stored = db_session.get(Order, other.id)
    assert other_stored is not None
    other_stored.status = "cancelled"
    db_session.flush()
    with pytest.raises(InvalidState) as closed:
        service.create_payment_intent(
            order_id=other_stored.id,
            idempotency_key=f"pay:{uuid.uuid4()}",
            method="online",
            provider_code="test",
        )
    assert "cannot receive an online payment" in str(closed.value)


def test_order_creation_rate_limit_rejects_after_the_ceiling(
    db_session: Session, monkeypatch
) -> None:
    monkeypatch.setattr(rate_limit, "ORDER_CREATE_LIMIT", 2)
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    lat, lon = float(latitude), float(longitude)

    _order(db_session, customer, branch.id, item.id, lat, lon)
    _order(db_session, customer, branch.id, item.id, lat, lon)
    with pytest.raises(HTTPException) as limited:
        _order(db_session, customer, branch.id, item.id, lat, lon)

    assert limited.value.status_code == 429
    assert "Retry-After" in (limited.value.headers or {})


def test_quote_rate_limit_is_separate_from_order_creation(
    db_session: Session, monkeypatch
) -> None:
    monkeypatch.setattr(rate_limit, "QUOTE_LIMIT", 1)
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    payload = OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
        delivery_address="حد العروض",
        latitude=float(latitude),
        longitude=float(longitude),
    )
    quote_order(db_session, customer, payload)
    with pytest.raises(HTTPException) as limited:
        quote_order(db_session, customer, payload)
    assert limited.value.status_code == 429

    # The order scope is untouched by quote throttling.
    _order(db_session, customer, branch.id, item.id, float(latitude), float(longitude))


def test_concurrent_duplicate_order_creation_yields_one_order() -> None:
    with _ephemeral_engine() as engine:
        with Session(engine) as setup:
            seed_global_roles(setup)
            branch, item, latitude, longitude = _fixture(setup)
            customer = _user(setup, _role(setup, "customer"))
            setup.commit()
            customer_id = customer.id
            branch_id, item_id = branch.id, item.id

        payload = OrderCreateRequest(
            branch_id=branch_id,
            items=[OrderItemCreateRequest(item_id=item_id, quantity=1)],
            delivery_address="سباق التكرار",
            latitude=float(latitude),
            longitude=float(longitude),
        )
        key = f"race:{uuid.uuid4()}"
        results: dict[str, str] = {}
        barrier = threading.Barrier(2)
        lock = threading.Lock()

        def _create(tag: str) -> None:
            with Session(engine) as session:
                actor = session.get(User, customer_id)
                assert actor is not None
                barrier.wait(timeout=10)
                try:
                    created = create_order(session, actor, payload, key)
                    session.commit()
                    outcome = str(created.id)
                except Exception as exc:  # noqa: BLE001 - asserted below
                    session.rollback()
                    outcome = f"error:{type(exc).__name__}"
                with lock:
                    results[tag] = outcome

        threads = [threading.Thread(target=_create, args=(tag,)) for tag in ("a", "b")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        assert results["a"] == results["b"], results
        assert not results["a"].startswith("error:"), results
        with Session(engine) as verify:
            count = verify.scalar(
                select(func.count(Order.id)).where(Order.idempotency_key == key)
            )
        assert count == 1
