from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.catalog import Branch, BranchItem, Category, Item, Menu
from app.models.courier import CourierProfile
from app.models.delivery import OrderDelivery, OrderLocationPing
from app.models.delivery_pricing import DeliveryFeeQuote
from app.models.identity import Permission, Role, User
from app.models.orders import Order, OrderEvent
from app.models.stores import StoreMembership, StoreRole, StoreRolePermission
from app.schemas.delivery_tracking import CourierLocationRequest
from app.schemas.orders import OrderCreateRequest, OrderItemCreateRequest
from app.scripts.seed_global_roles import seed_global_roles
from app.services import delivery_pricing_service as delivery_pricing
from app.services import delivery_tracking as tracking
from app.services.orders import create_order, update_order_status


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


def _fixture(session: Session):
    row = session.execute(
        select(
            Branch,
            Item,
            func.ST_Y(Branch.location),
            func.ST_X(Branch.location),
        )
        .join(BranchItem, BranchItem.branch_id == Branch.id)
        .join(Item, Item.id == BranchItem.item_id)
        .join(Category, Category.id == Item.category_id)
        .join(Menu, Menu.id == Category.menu_id)
        .where(
            Branch.is_test_data.is_(True),
            Branch.test_data_retired.is_(False),
            Branch.test_service_status == "open",
            BranchItem.is_available.is_(True),
            Item.is_active.is_(True),
            Category.is_active.is_(True),
            Menu.is_active.is_(True),
            Menu.branch_id == Branch.id,
        )
        .order_by(Branch.id, Item.id)
        .limit(1)
    ).one_or_none()
    assert row is not None, "sofra_test must contain an open branch with an item"
    return row


def _role(session: Session, key: str) -> Role:
    role = session.scalar(select(Role).where(Role.key == key))
    assert role is not None, f"role {key} must exist"
    return role


def _user(session: Session, role: Role | None, *, phone: str | None = None) -> User:
    user = User(
        phone_e164=phone or f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash="delivery-tracking-test-only",
        role_id=role.id if role else None,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    if role is not None:
        user.global_role = role
        if role.key == "courier":
            # Availability is explicit and defaults offline. Delivery fixtures
            # represent couriers who are already working, so they start online;
            # availability tests switch this off deliberately.
            session.add(CourierProfile(user_id=user.id, availability="online"))
            session.flush()
    return user


def _store_member(session: Session, store_id: uuid.UUID) -> User:
    store_role = session.scalar(
        select(StoreRole).where(
            StoreRole.store_id == store_id,
            StoreRole.key == "order_staff",
            StoreRole.is_active.is_(True),
        )
    )
    assert store_role is not None
    assert (
        session.scalar(
            select(Permission.id)
            .join(
                StoreRolePermission,
                StoreRolePermission.permission_id == Permission.id,
            )
            .where(
                StoreRolePermission.store_role_id == store_role.id,
                Permission.key == "orders.manage",
                Permission.is_active.is_(True),
            )
        )
        is not None
    )
    user = _user(session, None)
    session.add(
        StoreMembership(
            store_id=store_id,
            user_id=user.id,
            store_role_id=store_role.id,
            status="active",
        )
    )
    session.flush()
    return user


def _order(session: Session, customer: User, branch_id, item_id, lat, lon):
    return create_order(
        session,
        customer,
        OrderCreateRequest(
            branch_id=branch_id,
            items=[OrderItemCreateRequest(item_id=item_id, quantity=1)],
            delivery_address="Tracking test address",
            latitude=lat,
            longitude=lon,
        ),
        f"track:{uuid.uuid4()}",
    )


def _ready_order(session: Session, order, staff: User) -> None:
    for next_status in ("accepted", "preparing", "ready"):
        update_order_status(session, staff, order.id, next_status, None)


def test_full_delivery_lifecycle_records_gps_distance(db_session: Session) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)

    assigned = tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert assigned.state == "assigned"
    assert assigned.courier.id == courier.id
    assert assigned.order_status == "ready"

    picked = tracking.pickup_order(db_session, courier, order.id)
    assert picked.state == "picked_up"
    assert picked.order_status == "out_for_delivery"
    assert picked.picked_up_at is not None

    start = datetime.now(timezone.utc)
    first = tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=float(latitude),
            longitude=float(longitude),
            accuracy_m=6.0,
            recorded_at=start,
        ),
    )
    assert first.ping_count == 1
    assert first.cumulative_distance_m == 0
    assert first.latest_location is not None

    # ~1.11 km north of the first fix: the server must accumulate the segment.
    second = tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=float(latitude) + 0.01,
            longitude=float(longitude),
            accuracy_m=4.5,
            recorded_at=start + timedelta(seconds=60),
        ),
    )
    assert second.ping_count == 2
    assert 1000 <= second.cumulative_distance_m <= 1200
    assert second.pings[-1].segment_distance_m == second.cumulative_distance_m

    done = tracking.complete_delivery(db_session, courier, order.id, "Left at the door")
    assert done.state == "delivered"
    assert done.order_status == "delivered"
    assert done.delivered_at is not None

    # The customer sees the same trail and a complete order timeline.
    customer_view = tracking.get_delivery(db_session, customer, order.id)
    assert customer_view.state == "delivered"
    assert len(customer_view.pings) == 2
    event_types = db_session.scalars(
        select(OrderEvent.event_type).where(OrderEvent.order_id == order.id)
    ).all()
    assert "courier_assigned" in event_types
    assert "courier_picked_up" in event_types
    assert "courier_location" in event_types
    assert "delivery_completed" in event_types


def test_assignment_requires_store_permission_and_active_courier(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    not_a_courier = _user(db_session, _role(db_session, "customer"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)

    with pytest.raises(HTTPException) as denied:
        tracking.assign_courier(db_session, customer, order.id, courier.id)
    assert denied.value.status_code == 403

    with pytest.raises(HTTPException) as invalid:
        tracking.assign_courier(db_session, staff, order.id, not_a_courier.id)
    assert invalid.value.status_code == 422

    tracking.assign_courier(db_session, staff, order.id, courier.id)
    with pytest.raises(HTTPException) as duplicate:
        tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert duplicate.value.status_code == 409


def test_pickup_must_be_ready_and_only_by_assigned_courier(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    other_courier = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )

    # Assignment before the store accepts the order is refused.
    with pytest.raises(HTTPException) as not_assignable:
        tracking.assign_courier(db_session, staff, order.id, courier.id)
    assert not_assignable.value.status_code == 409

    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)

    with pytest.raises(HTTPException) as wrong_courier:
        tracking.pickup_order(db_session, other_courier, order.id)
    assert wrong_courier.value.status_code == 403

    with pytest.raises(HTTPException) as wrong_role:
        tracking.pickup_order(db_session, customer, order.id)
    assert wrong_role.value.status_code == 403


def test_out_of_order_and_replayed_locations_are_rejected(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    tracking.pickup_order(db_session, courier, order.id)

    now = datetime.now(timezone.utc)
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=float(latitude), longitude=float(longitude), recorded_at=now
        ),
    )
    with pytest.raises(HTTPException) as stale:
        tracking.record_location(
            db_session,
            courier,
            order.id,
            CourierLocationRequest(
                latitude=float(latitude) + 0.001,
                longitude=float(longitude),
                recorded_at=now - timedelta(minutes=5),
            ),
        )
    assert stale.value.status_code == 409

    # A rejected fix must not advance the stored trail.
    view = tracking.get_delivery(db_session, customer, order.id)
    assert view.ping_count == 1
    assert view.cumulative_distance_m == 0


def test_delivery_completion_is_idempotent_and_loyalty_is_awarded_once(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    tracking.pickup_order(db_session, courier, order.id)
    tracking.complete_delivery(db_session, courier, order.id, None)
    tracking.complete_delivery(db_session, courier, order.id, None)

    completed = db_session.scalar(
        select(func.count(OrderEvent.id)).where(
            OrderEvent.order_id == order.id,
            OrderEvent.event_type == "delivery_completed",
        )
    )
    assert completed == 1
    assert db_session.scalar(select(Order.status).where(Order.id == order.id)) == (
        "delivered"
    )


def test_tracking_is_hidden_from_unrelated_users(db_session: Session) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    stranger = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)

    with pytest.raises(HTTPException) as hidden:
        tracking.get_delivery(db_session, stranger, order.id)
    assert hidden.value.status_code == 404

    assert tracking.get_delivery(db_session, staff, order.id).state == "assigned"
    assert tracking.get_delivery(db_session, courier, order.id).state == "assigned"


def test_location_is_rejected_after_delivery_completion(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)
    tracking.pickup_order(db_session, courier, order.id)
    tracking.complete_delivery(db_session, courier, order.id, None)

    with pytest.raises(HTTPException) as closed:
        tracking.record_location(
            db_session,
            courier,
            order.id,
            CourierLocationRequest(
                latitude=float(latitude), longitude=float(longitude)
            ),
        )
    assert closed.value.status_code == 409


def test_zero_coordinate_fix_is_rejected_by_schema() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        CourierLocationRequest(latitude=0, longitude=0)


def _unused(*args: Any) -> None:  # pragma: no cover - keeps imports honest
    del args


# ---------------------------------------------------------------------------
# Security and state-machine regressions (post-implementation audit)
# ---------------------------------------------------------------------------


def _assigned_delivery(session: Session):
    branch, item, latitude, longitude = _fixture(session)
    customer = _user(session, _role(session, "customer"))
    staff = _store_member(session, branch.store_id)
    courier = _user(session, _role(session, "courier"))
    order = _order(
        session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(session, order, staff)
    tracking.assign_courier(session, staff, order.id, courier.id)
    return branch, order, customer, staff, courier, float(latitude), float(longitude)


def test_customer_and_unassigned_courier_cannot_report_or_finish(
    db_session: Session,
) -> None:
    _branch, order, customer, staff, courier, latitude, longitude = _assigned_delivery(
        db_session
    )
    intruder = _user(db_session, _role(db_session, "courier"))
    tracking.pickup_order(db_session, courier, order.id)

    for actor in (customer, intruder, staff):
        with pytest.raises(HTTPException) as denied:
            tracking.record_location(
                db_session,
                actor,
                order.id,
                CourierLocationRequest(latitude=latitude, longitude=longitude),
            )
        assert denied.value.status_code == 403, actor.phone_e164

        with pytest.raises(HTTPException) as denied_complete:
            tracking.complete_delivery(db_session, actor, order.id, None)
        assert denied_complete.value.status_code == 403, actor.phone_e164

    # Nothing leaked into the trail from the rejected attempts.
    view = tracking.get_delivery(db_session, customer, order.id)
    assert view.ping_count == 0


def test_location_reports_stop_after_cancellation(db_session: Session) -> None:
    from app.services.orders import (
        cancel_or_request_cancellation,
        decide_cancellation_request,
    )

    _branch, order, customer, staff, courier, latitude, longitude = _assigned_delivery(
        db_session
    )
    tracking.pickup_order(db_session, courier, order.id)
    now = datetime.now(timezone.utc)
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(latitude=latitude, longitude=longitude, recorded_at=now),
    )

    cancel_or_request_cancellation(
        db_session, customer, order.id, "Customer changed their mind."
    )
    decide_cancellation_request(
        db_session, staff, order.id, "approved", "Approved by the store."
    )

    with pytest.raises(HTTPException) as closed:
        tracking.record_location(
            db_session,
            courier,
            order.id,
            CourierLocationRequest(
                latitude=latitude + 0.001,
                longitude=longitude,
                recorded_at=now + timedelta(minutes=1),
            ),
        )
    assert closed.value.status_code == 409
    view = tracking.get_delivery(db_session, staff, order.id)
    assert view.ping_count == 1
    assert view.order_status == "cancelled"


def test_far_future_fix_is_rejected(db_session: Session) -> None:
    _branch, order, _customer, _staff, courier, latitude, longitude = (
        _assigned_delivery(db_session)
    )
    tracking.pickup_order(db_session, courier, order.id)

    with pytest.raises(HTTPException) as future:
        tracking.record_location(
            db_session,
            courier,
            order.id,
            CourierLocationRequest(
                latitude=latitude,
                longitude=longitude,
                recorded_at=datetime.now(timezone.utc) + timedelta(days=365),
            ),
        )
    assert future.value.status_code == 422


def test_completion_is_blocked_while_cancellation_is_pending(
    db_session: Session,
) -> None:
    from app.services.orders import cancel_or_request_cancellation

    _branch, order, customer, _staff, courier, _latitude, _longitude = (
        _assigned_delivery(db_session)
    )
    tracking.pickup_order(db_session, courier, order.id)
    cancel_or_request_cancellation(
        db_session, customer, order.id, "Please cancel my order."
    )

    with pytest.raises(HTTPException) as pending:
        tracking.complete_delivery(db_session, courier, order.id, None)
    assert pending.value.status_code == 409
    assert db_session.scalar(select(Order.status).where(Order.id == order.id)) == (
        "out_for_delivery"
    )


def test_admin_can_assign_and_close_but_not_skip_states(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    admin = _user(db_session, _role(db_session, "admin"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)

    assigned = tracking.assign_courier(db_session, admin, order.id, courier.id)
    assert assigned.state == "assigned"

    # Admin cannot jump straight to delivered without a pickup.
    with pytest.raises(HTTPException) as skipped:
        tracking.complete_delivery(db_session, admin, order.id, None)
    assert skipped.value.status_code == 409

    tracking.pickup_order(db_session, admin, order.id)
    done = tracking.complete_delivery(db_session, admin, order.id, None)
    assert done.state == "delivered"


def test_staff_of_another_store_cannot_assign_a_courier(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    other_branch = db_session.scalar(
        select(Branch)
        .where(Branch.store_id != branch.store_id, Branch.is_test_data.is_(True))
        .limit(1)
    )
    assert other_branch is not None
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    outsider = _store_member(db_session, other_branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)

    with pytest.raises(HTTPException) as denied:
        tracking.assign_courier(db_session, outsider, order.id, courier.id)
    assert denied.value.status_code == 403


def test_revoked_courier_role_loses_delivery_access(db_session: Session) -> None:
    _branch, order, _customer, _staff, courier, _latitude, _longitude = (
        _assigned_delivery(db_session)
    )
    courier.global_role = _role(db_session, "customer")
    db_session.flush()

    with pytest.raises(HTTPException) as denied:
        tracking.pickup_order(db_session, courier, order.id)
    assert denied.value.status_code == 403


# ---------------------------------------------------------------------------
# Delivery lifecycle <-> order lifecycle, re-assignment and ping budgets
# ---------------------------------------------------------------------------


def test_cancellation_closes_the_delivery_row(db_session: Session) -> None:
    from app.services.orders import (
        cancel_or_request_cancellation,
        decide_cancellation_request,
    )

    _branch, order, customer, staff, courier, latitude, longitude = _assigned_delivery(
        db_session
    )
    tracking.pickup_order(db_session, courier, order.id)

    cancel_or_request_cancellation(
        db_session, customer, order.id, "Customer changed their mind."
    )
    decide_cancellation_request(
        db_session, staff, order.id, "approved", "Approved by the store."
    )

    view = tracking.get_delivery(db_session, staff, order.id)
    assert view.order_status == "cancelled"
    assert view.state == "cancelled"
    delivery = db_session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert delivery is not None
    assert delivery.cancelled_at is not None
    assert delivery.delivered_at is None

    # A retried decision cannot re-open or re-close the row.
    with pytest.raises(HTTPException) as duplicate:
        decide_cancellation_request(
            db_session, staff, order.id, "approved", "Approved by the store."
        )
    assert duplicate.value.status_code == 409
    assert delivery.state == "cancelled"


def test_cancel_delivery_is_idempotent_and_never_downgrades_delivered(
    db_session: Session,
) -> None:
    from app.services.delivery_state import cancel_delivery_for_order

    _branch, order, _customer, _staff, courier, _latitude, _longitude = (
        _assigned_delivery(db_session)
    )
    tracking.pickup_order(db_session, courier, order.id)
    tracking.complete_delivery(db_session, courier, order.id, None)

    with pytest.raises(HTTPException) as protected:
        cancel_delivery_for_order(db_session, order.id)
    assert protected.value.status_code == 409

    # Unknown order id: nothing to close, no exception.
    assert cancel_delivery_for_order(db_session, uuid.uuid4()) is None


def test_reassignment_before_pickup_swaps_courier_and_keeps_trail(
    db_session: Session,
) -> None:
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

    start = datetime.now(timezone.utc)
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=float(latitude), longitude=float(longitude), recorded_at=start
        ),
    )

    swapped = tracking.assign_courier(db_session, staff, order.id, replacement.id)
    assert swapped.courier.id == replacement.id
    assert swapped.state == "assigned"
    # The trail is auditable history: distance and count survive the swap.
    assert swapped.ping_count == 1
    assert swapped.cumulative_distance_m == 0

    # The previous courier loses access immediately.
    with pytest.raises(HTTPException) as denied:
        tracking.pickup_order(db_session, courier, order.id)
    assert denied.value.status_code == 403

    assert tracking.pickup_order(db_session, replacement, order.id).state == "picked_up"

    # After pickup the food is with the courier: no reassignment.
    late = _user(db_session, _role(db_session, "courier"))
    with pytest.raises(HTTPException) as locked:
        tracking.assign_courier(db_session, staff, order.id, late.id)
    assert locked.value.status_code == 409


def test_ping_budget_is_enforced_with_retry_after(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tracking, "COURIER_PING_LIMIT", 2)
    _branch, order, _customer, _staff, courier, latitude, longitude = (
        _assigned_delivery(db_session)
    )
    tracking.pickup_order(db_session, courier, order.id)
    start = datetime.now(timezone.utc)
    for offset in (0, 5):
        tracking.record_location(
            db_session,
            courier,
            order.id,
            CourierLocationRequest(
                latitude=latitude,
                longitude=longitude,
                recorded_at=start + timedelta(seconds=offset),
            ),
        )

    with pytest.raises(HTTPException) as limited:
        tracking.record_location(
            db_session,
            courier,
            order.id,
            CourierLocationRequest(
                latitude=latitude,
                longitude=longitude,
                recorded_at=start + timedelta(seconds=10),
            ),
        )
    assert limited.value.status_code == 429
    retry_after = (limited.value.headers or {}).get("Retry-After")
    assert retry_after is not None and int(retry_after) >= 1

    # Rejected reports do not grow the trail.
    assert tracking.get_delivery(db_session, courier, order.id).ping_count == 2


def test_per_delivery_tracking_ceiling_is_enforced(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tracking, "MAX_PINGS_PER_DELIVERY", 1)
    _branch, order, _customer, _staff, courier, latitude, longitude = (
        _assigned_delivery(db_session)
    )
    tracking.pickup_order(db_session, courier, order.id)
    start = datetime.now(timezone.utc)
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=latitude, longitude=longitude, recorded_at=start
        ),
    )

    with pytest.raises(HTTPException) as capped:
        tracking.record_location(
            db_session,
            courier,
            order.id,
            CourierLocationRequest(
                latitude=latitude,
                longitude=longitude,
                recorded_at=start + timedelta(seconds=30),
            ),
        )
    assert capped.value.status_code == 409


def test_stale_first_fix_is_rejected(db_session: Session) -> None:
    _branch, order, _customer, _staff, courier, latitude, longitude = (
        _assigned_delivery(db_session)
    )
    tracking.pickup_order(db_session, courier, order.id)

    with pytest.raises(HTTPException) as stale:
        tracking.record_location(
            db_session,
            courier,
            order.id,
            CourierLocationRequest(
                latitude=latitude,
                longitude=longitude,
                recorded_at=datetime.now(timezone.utc) - timedelta(hours=1),
            ),
        )
    assert stale.value.status_code == 422
    assert tracking.get_delivery(db_session, courier, order.id).ping_count == 0


def test_approving_a_cancellation_cannot_downgrade_a_delivered_order(
    db_session: Session,
) -> None:
    from app.services.orders import decide_cancellation_request

    _branch, order, customer, staff, courier, _latitude, _longitude = (
        _assigned_delivery(db_session)
    )
    tracking.pickup_order(db_session, courier, order.id)
    tracking.complete_delivery(db_session, courier, order.id, None)

    # Whatever left a request behind (a crash between two writes), approving it
    # must never turn a delivered order into a cancelled one.
    stored = db_session.get(Order, order.id)
    assert stored is not None
    stored.cancel_request_by = "customer"
    stored.cancel_request_status = "pending"
    stored.cancel_request_reason = "late request"
    db_session.flush()

    with pytest.raises(HTTPException) as final_state:
        decide_cancellation_request(db_session, staff, order.id, "approved", "ok")
    assert final_state.value.status_code == 409
    db_session.refresh(stored)
    assert stored.status == "delivered"


def test_documented_ping_budget_values() -> None:
    assert tracking.COURIER_PING_LIMIT == 30
    assert tracking.COURIER_PING_WINDOW == timedelta(minutes=1)
    assert tracking.MAX_PINGS_PER_DELIVERY == 5_000
    assert tracking._MAX_FIX_AGE == timedelta(minutes=10)


def test_ping_budget_is_serialised_across_worker_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two independent connections must not both pass the same counter check.

    Runs on its own throwaway cluster: the fixtures are committed so two real
    concurrent transactions can race the limiter (the multi-worker case), and
    the committed rows never leak into the shared test database that other
    tests inspect with global counts.
    """
    from sqlalchemy import create_engine

    from tests.ephemeral_postgres import ephemeral_test_database

    monkeypatch.setattr(tracking, "COURIER_PING_LIMIT", 1)
    start = datetime.now(timezone.utc)
    with ephemeral_test_database() as database:
        engine = create_engine(
        database.test_url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
        },
    )
        try:
            _run_ping_budget_race(engine, start, [])
        finally:
            engine.dispose()


def _run_ping_budget_race(engine: Any, start: datetime, outcomes: list[str]) -> None:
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
        tracking.pickup_order(setup, courier, order.id)
        setup.commit()
        order_id, courier_id = order.id, courier.id

    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def _report(offset: int) -> None:
        with Session(engine) as session:
            actor = session.get(User, courier_id)
            assert actor is not None
            barrier.wait(timeout=10)
            try:
                tracking.record_location(
                    session,
                    actor,
                    order_id,
                    CourierLocationRequest(
                        latitude=float(latitude),
                        longitude=float(longitude),
                        recorded_at=start + timedelta(seconds=offset),
                    ),
                )
                session.commit()
                outcome = "accepted"
            except HTTPException as exc:
                session.rollback()
                outcome = str(exc.status_code)
            with lock:
                outcomes.append(outcome)

    threads = [threading.Thread(target=_report, args=(offset,)) for offset in (0, 5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["429", "accepted"], outcomes
    with Session(engine) as verify:
        stored = verify.scalar(
            select(func.count()).select_from(
                select(OrderLocationPing.id)
                .where(OrderLocationPing.courier_id == courier_id)
                .subquery()
            )
        )
        assert int(stored or 0) == 1
        delivery = verify.scalar(
            select(OrderDelivery).where(OrderDelivery.order_id == order_id)
        )
        assert delivery is not None and delivery.ping_count == 1


def test_cancellation_and_completion_cannot_both_win() -> None:
    """Concurrent cancel-decision and delivery-completion on real connections.

    The two operations take the same order row lock, so exactly one outcome is
    persisted and the delivery row always matches the order.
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
            _run_cancel_completion_race(engine)
        finally:
            engine.dispose()


def _run_cancel_completion_race(engine: Any) -> None:
    import threading

    from app.services.orders import (
        cancel_or_request_cancellation,
        decide_cancellation_request,
    )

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
        tracking.pickup_order(setup, courier, order.id)
        cancel_or_request_cancellation(
            setup, customer, order.id, "Customer changed their mind."
        )
        setup.commit()
        order_id, staff_id, courier_id = order.id, staff.id, courier.id

    results: dict[str, str] = {}
    barrier = threading.Barrier(2)
    lock = threading.Lock()

    def _decide() -> None:
        with Session(engine) as session:
            actor = session.get(User, staff_id)
            assert actor is not None
            barrier.wait(timeout=10)
            try:
                decide_cancellation_request(
                    session, actor, order_id, "approved", "Approved by the store."
                )
                session.commit()
                outcome = "cancelled"
            except HTTPException as exc:
                session.rollback()
                outcome = str(exc.status_code)
            with lock:
                results["cancel"] = outcome

    def _complete() -> None:
        with Session(engine) as session:
            actor = session.get(User, courier_id)
            assert actor is not None
            barrier.wait(timeout=10)
            try:
                tracking.complete_delivery(session, actor, order_id, None)
                session.commit()
                outcome = "delivered"
            except HTTPException as exc:
                session.rollback()
                outcome = str(exc.status_code)
            with lock:
                results["complete"] = outcome

    threads = [
        threading.Thread(target=_decide),
        threading.Thread(target=_complete),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert results == {"cancel": "cancelled", "complete": "409"}, results
    with Session(engine) as verify:
        stored = verify.get(Order, order_id)
        assert stored is not None
        assert stored.status == "cancelled"
        assert stored.cancel_request_status == "approved"
        delivery = verify.scalar(
            select(OrderDelivery).where(OrderDelivery.order_id == order_id)
        )
        assert delivery is not None
        assert delivery.state == "cancelled"
        assert delivery.delivered_at is None
        event_types = verify.scalars(
            select(OrderEvent.event_type).where(OrderEvent.order_id == order_id)
        ).all()
        assert "delivery_completed" not in event_types


# --- Live trip figures: remaining distance and ETA -------------------------


def test_great_circle_distance_matches_a_known_ground_distance() -> None:
    # 0.01 degrees of latitude is ~1112 m on the mean Earth sphere; the helper
    # must use the same sphere PostGIS ST_DistanceSphere uses for the segments.
    north = tracking.great_circle_distance_m(32.0728, 36.0880, 32.0828, 36.0880)
    assert 1100 <= north <= 1125
    assert tracking.great_circle_distance_m(32.0728, 36.0880, 32.0728, 36.0880) == 0
    # A degree of longitude is shorter at Zarqa's latitude than at the equator.
    east = tracking.great_circle_distance_m(32.0728, 36.0880, 32.0728, 36.0980)
    assert 900 <= east <= 960
    assert east < north


def _trip(
    db_session: Session, *, destination_offset: float = 0.02
) -> tuple[Order, User, User, float, float]:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    created = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, created, staff)
    tracking.assign_courier(db_session, staff, created.id, courier.id)
    tracking.pickup_order(db_session, courier, created.id)
    order = db_session.scalar(select(Order).where(Order.id == created.id))
    assert order is not None
    # Move the destination away from the branch: the estimate is about the
    # customer's address, which the courier has not reached yet.
    order.latitude = order.latitude + Decimal(str(destination_offset))
    db_session.flush()
    return order, customer, courier, float(latitude), float(longitude)


def test_trip_figures_are_reported_only_from_trustworthy_data(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude = _fixture(db_session)
    customer = _user(db_session, _role(db_session, "customer"))
    staff = _store_member(db_session, branch.store_id)
    courier = _user(db_session, _role(db_session, "courier"))
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)

    assigned = tracking.assign_courier(db_session, staff, order.id, courier.id)
    # No courier fix yet: nothing to measure, and the basis says exactly that.
    assert assigned.remaining_distance_m is None
    assert assigned.estimated_minutes_remaining is None
    assert assigned.eta_basis == tracking.ETA_BASIS_NO_LOCATION


def test_remaining_distance_is_measured_and_eta_waits_for_movement(
    db_session: Session,
) -> None:
    order, _customer, courier, latitude, longitude = _trip(db_session)
    now = datetime.now(timezone.utc)

    first = tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=latitude, longitude=longitude, accuracy_m=8.0, recorded_at=now
        ),
    )
    # Destination is ~2.2 km north of the branch, where the courier still stands.
    assert first.remaining_distance_m is not None
    assert 2150 <= first.remaining_distance_m <= 2300
    # One fix proves a position but not a speed: no ETA is invented.
    assert first.estimated_minutes_remaining is None
    assert first.eta_basis == tracking.ETA_BASIS_INSUFFICIENT


def test_eta_uses_the_observed_speed_and_stops_when_the_trip_ends(
    db_session: Session,
) -> None:
    order, customer, courier, latitude, longitude = _trip(db_session)
    delivery = db_session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert delivery is not None
    # The trip started two minutes ago: set that explicitly so the observed
    # speed is derived from server data instead of waiting for real time.
    delivery.picked_up_at = datetime.now(timezone.utc) - timedelta(minutes=3)
    db_session.flush()

    now = datetime.now(timezone.utc)
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=latitude,
            longitude=longitude,
            recorded_at=now - timedelta(minutes=2),
        ),
    )
    second = tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=latitude + 0.01,
            longitude=longitude,
            recorded_at=now - timedelta(minutes=1),
        ),
    )
    # 1.11 km driven in ~2 minutes (~33 km/h) leaves the same distance to go.
    assert 1000 <= second.cumulative_distance_m <= 1200
    assert second.remaining_distance_m is not None
    assert 1000 <= second.remaining_distance_m <= 1200
    assert second.estimated_minutes_remaining is not None
    assert 1 <= second.estimated_minutes_remaining <= 10
    assert second.eta_basis == tracking.ETA_BASIS_OBSERVED_SPEED

    tracking.complete_delivery(db_session, courier, order.id, None)
    finished = tracking.get_delivery(db_session, customer, order.id)
    assert finished.remaining_distance_m == 0
    assert finished.estimated_minutes_remaining is None
    assert finished.eta_basis == tracking.ETA_BASIS_TRIP_FINISHED


# --- Service area: the server refuses an address outside the radius ---------


def test_an_address_outside_the_branch_area_is_refused_and_audited(
    db_session: Session,
) -> None:
    branch, _item, latitude, longitude = _fixture(db_session)
    assert branch.delivery_radius_m is not None
    # ~11 km north of the branch: past the 7 km radius of the Zarqa test branch.
    with pytest.raises(HTTPException) as refused:
        delivery_pricing.quote(
            db_session,
            branch_id=branch.id,
            latitude=float(latitude) + 0.1,
            longitude=float(longitude),
            subtotal=Decimal("5.000"),
        )
    assert refused.value.status_code == 409
    assert "outside" in str(refused.value.detail).lower()

    db_session.flush()
    audit = db_session.scalar(
        select(DeliveryFeeQuote)
        .where(DeliveryFeeQuote.branch_id == branch.id)
        .order_by(DeliveryFeeQuote.created_at.desc())
    )
    assert audit is not None
    # The refusal is recorded, so an out-of-area attempt is visible in auditing
    # and no fee was ever computed for it.
    assert audit.status == "failed"
    assert audit.failure_reason == "outside_delivery_radius"
    assert audit.fee_total is None


def test_reading_a_delivery_is_rate_limited_per_user(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import delivery_tracking as routes
    from app.services import rate_limit

    # Generous by default (the customer's map polls every few seconds); pinned
    # low here so the guard itself is proven without 120 real requests.
    assert rate_limit.DELIVERY_READ_LIMIT >= 60
    monkeypatch.setattr(rate_limit, "DELIVERY_READ_LIMIT", 2)
    _branch, order, _customer, _staff, courier, _lat, _lon = _assigned_delivery(
        db_session
    )

    for _ in range(2):
        response = routes.get_order_delivery(
            order.id, user=courier, session=db_session, history=20
        )
        assert response.order_id == order.id

    with pytest.raises(HTTPException) as limited:
        routes.get_order_delivery(
            order.id, user=courier, session=db_session, history=20
        )
    assert limited.value.status_code == 429
    retry_after = (limited.value.headers or {}).get("Retry-After")
    assert retry_after is not None and int(retry_after) >= 1


def test_the_courier_task_list_is_rate_limited_per_user(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import delivery_tracking as routes
    from app.services import rate_limit

    assert rate_limit.COURIER_LIST_LIMIT >= 30
    monkeypatch.setattr(rate_limit, "COURIER_LIST_LIMIT", 1)
    _branch, order, _customer, _staff, courier, _lat, _lon = _assigned_delivery(
        db_session
    )
    routes.get_courier_deliveries(user=courier, session=db_session, limit=20)
    with pytest.raises(HTTPException) as limited:
        routes.get_courier_deliveries(user=courier, session=db_session, limit=20)
    assert limited.value.status_code == 429
    assert order.id is not None


def test_reading_an_order_shares_the_delivery_read_ceiling(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tracking loop reads the order *and* its delivery every tick.

    Only the delivery endpoint used to be limited, so half of every poll was an
    uncapped feed. Both now draw on the same per-user read budget.
    """
    from app.api.routes import orders as order_routes
    from app.services import rate_limit

    monkeypatch.setattr(rate_limit, "DELIVERY_READ_LIMIT", 1)
    _branch, order, customer, _staff, _courier, _lat, _lon = _assigned_delivery(
        db_session
    )

    response = order_routes.get_order(order.id, user=customer, session=db_session)
    assert response.id == order.id

    with pytest.raises(HTTPException) as limited:
        order_routes.get_order(order.id, user=customer, session=db_session)
    assert limited.value.status_code == 429
