"""Query-count and latency evidence for the critical paths.

Wall-clock numbers from a single laptop run are only a signal, so the assertions
here are on *query counts*: they cannot flake and they catch N+1 regressions.
The timings are printed for the report (run with ``-s``).
"""

from __future__ import annotations

import statistics
import time
import uuid
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session, joinedload

from app.models.identity import User
from app.schemas.orders import OrderCreateRequest, OrderItemCreateRequest
from app.scripts.seed_global_roles import seed_global_roles
from app.services import delivery_tracking as tracking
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


class StatementCounter:
    def __init__(self, engine) -> None:
        self.statements: list[str] = []
        self._engine = engine

    def _record(self, conn, cursor, statement, parameters, context, executemany):
        self.statements.append(statement)

    def __enter__(self) -> "StatementCounter":
        event.listen(self._engine, "before_cursor_execute", self._record)
        return self

    def __exit__(self, *exc) -> None:
        event.remove(self._engine, "before_cursor_execute", self._record)

    @property
    def count(self) -> int:
        return len(self.statements)


@contextmanager
def timed() -> Generator[dict[str, float], None, None]:
    box: dict[str, float] = {}
    started = time.perf_counter()
    try:
        yield box
    finally:
        box["seconds"] = time.perf_counter() - started


def _deliveries(session: Session, count: int, *, courier=None, staff=None):
    """Create ``count`` ready orders assigned to one courier."""
    branch, item, latitude, longitude = _fixture(session)
    staff = staff or _store_member(session, branch.store_id)
    courier = courier or _user(session, _role(session, "courier"))
    lat, lon = float(latitude), float(longitude)
    orders = []
    for _ in range(count):
        customer = _user(session, _role(session, "customer"))
        order = _order(session, customer, branch.id, item.id, lat, lon)
        _ready_order(session, order, staff)
        tracking.assign_courier(session, staff, order.id, courier.id)
        orders.append(order)
    return branch, item, staff, courier, orders, lat, lon


def test_courier_listing_uses_a_constant_number_of_queries(
    db_session: Session, test_engine
) -> None:
    _branch, _item, staff, courier, orders, _lat, _lon = _deliveries(db_session, 1)
    db_session.flush()
    db_session.expire_all()
    actor = db_session.scalar(
        select(User).options(joinedload(User.global_role)).where(User.id == courier.id)
    )
    assert actor is not None
    with StatementCounter(test_engine) as small:
        with timed() as clock:
            listed = tracking.list_courier_deliveries(db_session, actor)
        one_delivery_seconds = clock["seconds"]
    assert len(listed) == 1
    assert listed[0].item_count >= 1

    _branch, _item, _staff, _courier, extra, _lat, _lon = _deliveries(
        db_session, 5, courier=courier, staff=staff
    )
    db_session.flush()
    db_session.expire_all()
    actor = db_session.scalar(
        select(User).options(joinedload(User.global_role)).where(User.id == courier.id)
    )
    assert actor is not None
    with StatementCounter(test_engine) as large:
        listed = tracking.list_courier_deliveries(db_session, actor)
    assert len(listed) == len(orders) + len(extra)

    print(
        f"\ncourier listing: {small.count} statements for 1 delivery, "
        f"{large.count} for {len(listed)} deliveries "
        f"({one_delivery_seconds * 1000:.1f} ms)"
    )
    # deliveries+orders, couriers, newest pings, item counts, the recorded
    # delivery failures, the administrative GPS exceptions, and the
    # branch-location batch (one query for the whole page, not per row).
    # All sets are batched for the whole page, so the count stays constant.
    assert small.count <= 10
    assert small.count == large.count


def test_order_creation_query_count_does_not_grow_with_the_cart(
    db_session: Session, test_engine
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    lat, lon = float(latitude), float(longitude)

    def _payload(quantity: int) -> OrderCreateRequest:
        return OrderCreateRequest(
            branch_id=branch.id,
            items=[OrderItemCreateRequest(item_id=item.id, quantity=quantity)],
            delivery_address="قياس الاستعلامات",
            latitude=lat,
            longitude=lon,
        )

    db_session.flush()
    with StatementCounter(test_engine) as single:
        with timed() as clock:
            create_order(db_session, customer, _payload(1), f"perf:{uuid.uuid4()}")
        create_seconds = clock["seconds"]

    with StatementCounter(test_engine) as bundled:
        create_order(db_session, customer, _payload(5), f"perf:{uuid.uuid4()}")

    print(
        f"\norder creation: {single.count} statements (1 line) vs "
        f"{bundled.count} (5 lines of the same item); "
        f"{create_seconds * 1000:.1f} ms"
    )
    assert bundled.count <= single.count + 2


def test_quote_and_tracking_latency_are_reported(
    db_session: Session, test_engine
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    lat, lon = float(latitude), float(longitude)
    payload = OrderCreateRequest(
        branch_id=branch.id,
        items=[OrderItemCreateRequest(item_id=item.id, quantity=1)],
        delivery_address="قياس الزمن",
        latitude=lat,
        longitude=lon,
    )

    quote_times = []
    for _ in range(10):
        with timed() as clock:
            quote_order(db_session, customer, payload)
        quote_times.append(clock["seconds"] * 1000)

    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    customer2 = _user(db_session, _role(db_session, "customer"))
    order = _order(db_session, customer2, branch.id, item.id, lat, lon)
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)

    tracking_times = []
    for _ in range(10):
        with timed() as clock:
            tracking.get_delivery(db_session, customer2, order.id)
        tracking_times.append(clock["seconds"] * 1000)

    print(
        f"\nquote: median {statistics.median(quote_times):.1f} ms "
        f"(p95 {sorted(quote_times)[-1]:.1f} ms, n=10); "
        f"tracking read: median {statistics.median(tracking_times):.1f} ms "
        f"(p95 {sorted(tracking_times)[-1]:.1f} ms, n=10)"
    )
    assert statistics.median(quote_times) < 500
    assert statistics.median(tracking_times) < 200
