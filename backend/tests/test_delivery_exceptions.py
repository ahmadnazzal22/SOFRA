"""Delivery failure, out-of-address hand-over and GPS exception contracts.

Owner decisions A1, A6 and A7 are verified here on the disposable ``sofra_test``
database: the failure outcome never marks an order delivered, never cancels it
and never moves money; the out-of-address record carries a server-measured
distance and an honest ``unknown`` verdict; a GPS exception is a permission that
only a designated administrator can grant.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.delivery import OrderDelivery
from app.models.delivery_exceptions import (
    FAILURE_REASONS,
    DeliveryFailure,
    DeliveryFailureReview,
    DeliveryGpsException,
    DeliveryGpsExceptionAuthorization,
    DeliveryLocationException,
)
from app.models.finance import FinancePaymentIntent
from app.models.identity import User
from app.models.loyalty import LoyaltyLedgerEntry
from app.models.orders import Order, OrderEvent
from app.schemas.delivery_tracking import CourierLocationRequest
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


def _context(session: Session, *, courier_count: int = 1):
    branch, item, latitude, longitude = _fixture(session)
    customer = _user(session, _role(session, "customer"))
    staff = _store_member(session, branch.store_id)
    couriers = [
        _user(session, _role(session, "courier")) for _ in range(courier_count)
    ]
    admin = _user(session, _role(session, "admin"))
    return branch, item, latitude, longitude, customer, staff, couriers, admin


def _in_transit(
    session: Session, branch, item, latitude, longitude, customer, staff, courier
):
    order = _order(
        session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(session, order, staff)
    tracking.assign_courier(session, staff, order.id, courier.id)
    tracking.pickup_order(session, courier, order.id)
    return order


def _fail(session: Session, courier: User, order_id, **kwargs):
    return exceptions.fail_delivery(
        session,
        courier,
        order_id,
        reason=kwargs.pop("reason", "customer_unreachable"),
        note=kwargs.pop("note", None),
        **kwargs,
    )


# --------------------------------------------------------------------------
# A1 - delivery_failed
# --------------------------------------------------------------------------


def test_failure_is_refused_before_pickup(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _order(
        db_session, customer, branch.id, item.id, float(latitude), float(longitude)
    )
    _ready_order(db_session, order, staff)
    tracking.assign_courier(db_session, staff, order.id, courier.id)

    with pytest.raises(HTTPException) as failure:
        _fail(db_session, courier, order.id)
    assert failure.value.status_code == 409
    assert failure.value.headers["X-Sofra-Reason"] == "delivery_not_picked_up"


@pytest.mark.parametrize("reason", FAILURE_REASONS)
def test_every_reason_records_a_failure_without_closing_the_order(
    db_session: Session, reason: str
) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )

    payload = _fail(
        db_session,
        courier,
        order.id,
        reason=reason,
        note="لا يمكن الوصول إلى المبنى" if reason == "other" else None,
    )

    assert payload.order_status == "delivery_failed"
    assert payload.state == "delivery_failed"
    assert payload.failure is not None
    assert payload.failure.reason == reason
    assert payload.failure.status == "pending_review"
    assert payload.delivered_at is None
    assert payload.order_status != "delivered"

    stored = db_session.scalar(
        select(DeliveryFailure).where(DeliveryFailure.order_id == order.id)
    )
    assert stored is not None
    assert stored.courier_id == courier.id
    assert stored.reviewed_at is None

    delivery = db_session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert delivery is not None
    assert delivery.state == "delivery_failed"
    assert delivery.delivered_at is None

    order_row = db_session.get(Order, order.id)
    assert order_row is not None
    assert order_row.status == "delivery_failed"
    assert order_row.cancel_request_status is None


def test_failure_does_not_move_money_cod_or_loyalty(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )

    def counts() -> tuple[int, int, str]:
        payments = db_session.scalar(
            select(func.count(FinancePaymentIntent.id)).where(
                FinancePaymentIntent.order_id == order.id
            )
        )
        ledger = db_session.scalar(
            select(func.count(LoyaltyLedgerEntry.id)).where(
                LoyaltyLedgerEntry.order_id == order.id
            )
        )
        order_row = db_session.get(Order, order.id)
        assert order_row is not None
        return int(payments or 0), int(ledger or 0), order_row.payment_status

    before = counts()
    _fail(db_session, courier, order.id)
    assert counts() == before


def test_other_reason_requires_a_note(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    with pytest.raises(HTTPException) as failure:
        _fail(db_session, courier, order.id, reason="other")
    assert failure.value.status_code == 422
    assert failure.value.headers["X-Sofra-Reason"] == "delivery_failure_note_required"


def test_unknown_reason_is_refused(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    with pytest.raises(HTTPException) as failure:
        _fail(db_session, courier, order.id, reason="customer_was_rude")
    assert failure.value.status_code == 422


def test_another_courier_cannot_report_the_failure(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session, courier_count=2
    )
    assigned, other = couriers
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, assigned
    )
    with pytest.raises(HTTPException) as failure:
        _fail(db_session, other, order.id)
    assert failure.value.status_code == 403


def test_repeating_the_same_failure_returns_the_record(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    first = _fail(db_session, courier, order.id, reason="customer_refused")
    second = _fail(db_session, courier, order.id, reason="customer_refused")
    assert first.failure is not None and second.failure is not None
    assert second.failure.status == "pending_review"
    assert (
        db_session.scalar(
            select(func.count(DeliveryFailure.id)).where(
                DeliveryFailure.order_id == order.id
            )
        )
        == 1
    )

    with pytest.raises(HTTPException) as conflict:
        _fail(db_session, courier, order.id, reason="wrong_address")
    assert conflict.value.status_code == 409
    assert conflict.value.headers["X-Sofra-Reason"] == "delivery_already_failed"


def test_failed_delivery_cannot_be_completed(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    _fail(db_session, courier, order.id)
    with pytest.raises(HTTPException) as failure:
        tracking.complete_delivery(db_session, courier, order.id, None)
    assert failure.value.status_code == 409


# --------------------------------------------------------------------------
# A1 - administrative review
# --------------------------------------------------------------------------


def test_admin_review_upheld_is_single_and_immutable(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, admin = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    _fail(db_session, courier, order.id)

    decided = exceptions.review_failure(
        db_session, admin, order.id, decision="upheld", reason="Recorded as failed."
    )
    assert decided.status == "upheld"
    assert decided.reviewed_by_user_id == admin.id
    assert decided.reviewed_at is not None

    replay = exceptions.review_failure(
        db_session, admin, order.id, decision="upheld", reason="Recorded as failed."
    )
    assert replay.idempotent_replay is True

    with pytest.raises(HTTPException) as conflict:
        exceptions.review_failure(
            db_session, admin, order.id, decision="reopened", reason="Retry please."
        )
    assert conflict.value.status_code == 409
    assert (
        db_session.scalar(
            select(func.count(DeliveryFailureReview.id)).where(
                DeliveryFailureReview.order_id == order.id
            )
        )
        == 1
    )
    order_row = db_session.get(Order, order.id)
    assert order_row is not None and order_row.status == "delivery_failed"


def test_admin_review_reopened_returns_the_trip_to_transit(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, admin = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    _fail(db_session, courier, order.id)

    reopened = exceptions.review_failure(
        db_session, admin, order.id, decision="reopened", reason="Second attempt."
    )
    assert reopened.status == "reopened"
    order_row = db_session.get(Order, order.id)
    assert order_row is not None and order_row.status == "out_for_delivery"
    delivery = db_session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert delivery is not None and delivery.state == "picked_up"

    # The retry can now end normally, and the failure row is preserved.
    done = tracking.complete_delivery(db_session, courier, order.id, None)
    assert done.state == "delivered"
    assert (
        db_session.scalar(
            select(func.count(DeliveryFailure.id)).where(
                DeliveryFailure.order_id == order.id
            )
        )
        == 1
    )


def test_review_requires_an_administrator(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    _fail(db_session, courier, order.id)
    with pytest.raises(HTTPException) as failure:
        exceptions.review_failure(
            db_session, staff, order.id, decision="upheld", reason="No authority."
        )
    assert failure.value.status_code == 403


def test_review_queue_excludes_coordinates(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, admin = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    _fail(db_session, courier, order.id)
    queue = exceptions.list_failures(db_session, admin)
    assert queue
    serialized = queue[0].model_dump()
    for forbidden in ("latitude", "longitude", "delivery_address", "phone_e164"):
        assert forbidden not in serialized
    assert serialized["order_status"] == "delivery_failed"


def test_failure_writes_an_append_only_audit_event(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    _fail(db_session, courier, order.id, reason="access_issue")

    event_types = db_session.scalars(
        select(OrderEvent.event_type).where(OrderEvent.order_id == order.id)
    ).all()
    assert "delivery_failed" in event_types
    assert "delivery_completed" not in event_types


# --------------------------------------------------------------------------
# A6 - proximity and out-of-address records
# --------------------------------------------------------------------------


def test_proximity_is_unknown_while_no_tolerance_is_approved(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SOFRA_DELIVERY_ADDRESS_TOLERANCE_M", raising=False)
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=float(latitude),
            longitude=float(longitude),
            accuracy_m=8.0,
            recorded_at=datetime.now(timezone.utc),
        ),
    )
    payload = tracking.get_delivery(db_session, courier, order.id)
    assert payload.proximity is not None
    assert payload.proximity.state == "unknown"
    assert payload.proximity.tolerance_m is None
    assert payload.proximity.distance_m is not None


def test_proximity_compares_with_the_configured_tolerance(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOFRA_DELIVERY_ADDRESS_TOLERANCE_M", "50")
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    start = datetime.now(timezone.utc)
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=float(latitude),
            longitude=float(longitude),
            accuracy_m=5.0,
            recorded_at=start,
        ),
    )
    near = tracking.get_delivery(db_session, courier, order.id)
    assert near.proximity is not None
    assert near.proximity.state == "within"

    # ~111 m north: outside a 50 m tolerance.
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=float(latitude) + 0.001,
            longitude=float(longitude),
            accuracy_m=5.0,
            recorded_at=start + timedelta(seconds=20),
        ),
    )
    far = tracking.get_delivery(db_session, courier, order.id)
    assert far.proximity is not None
    assert far.proximity.state == "outside"
    assert far.proximity.distance_m is not None
    assert far.proximity.distance_m > 90


def test_location_exception_records_the_server_distance(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SOFRA_DELIVERY_ADDRESS_TOLERANCE_M", raising=False)
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    tracking.record_location(
        db_session,
        courier,
        order.id,
        CourierLocationRequest(
            latitude=float(latitude) + 0.002,
            longitude=float(longitude),
            accuracy_m=6.0,
            recorded_at=datetime.now(timezone.utc),
        ),
    )

    with pytest.raises(HTTPException) as missing_key:
        exceptions.record_location_exception(
            db_session,
            courier,
            order.id,
            reason="Handed over at the building gate",
            note=None,
            idempotency_key=None,
        )
    assert missing_key.value.status_code == 422

    first = exceptions.record_location_exception(
        db_session,
        courier,
        order.id,
        reason="Handed over at the building gate",
        note="Customer asked to meet at the gate",
        idempotency_key="loc-exception-0001",
    )
    assert first.proximity_state == "unknown"
    assert first.distance_m is not None and first.distance_m > 150
    assert first.idempotent_replay is False

    replay = exceptions.record_location_exception(
        db_session,
        courier,
        order.id,
        reason="Handed over at the building gate",
        note="Customer asked to meet at the gate",
        idempotency_key="loc-exception-0001",
    )
    assert replay.id == first.id
    assert replay.idempotent_replay is True

    with pytest.raises(HTTPException) as reused:
        exceptions.record_location_exception(
            db_session,
            courier,
            order.id,
            reason="A different reason",
            note=None,
            idempotency_key="loc-exception-0001",
        )
    assert reused.value.status_code == 409
    assert reused.value.headers["X-Sofra-Reason"] == "idempotency_key_reused"


def test_completion_can_link_a_location_exception(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    exception = exceptions.record_location_exception(
        db_session,
        courier,
        order.id,
        reason="Left with the building reception",
        note=None,
        idempotency_key="loc-exception-0002",
    )
    done = tracking.complete_delivery(
        db_session,
        courier,
        order.id,
        "Left with reception",
        location_exception_id=exception.id,
    )
    assert done.state == "delivered"
    assert done.location_exception is not None
    assert done.location_exception.id == exception.id


def test_completion_refuses_a_foreign_location_exception(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session, courier_count=2
    )
    assigned, other = couriers
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, assigned
    )
    other_order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, other
    )
    foreign = exceptions.record_location_exception(
        db_session,
        other,
        other_order.id,
        reason="Other trip",
        note=None,
        idempotency_key="loc-exception-0003",
    )
    with pytest.raises(HTTPException) as failure:
        tracking.complete_delivery(
            db_session,
            assigned,
            order.id,
            None,
            location_exception_id=foreign.id,
        )
    assert failure.value.status_code == 404
    stored = db_session.scalar(
        select(DeliveryLocationException).where(
            DeliveryLocationException.id == foreign.id
        )
    )
    assert stored is not None


# --------------------------------------------------------------------------
# A7 - GPS exception
# --------------------------------------------------------------------------


def _authorized_admin(session: Session, granter: User) -> User:
    target = _user(session, _role(session, "admin"))
    exceptions.grant_gps_exception_authority(
        session, granter, target_user_id=target.id, reason="Second administrator"
    )
    return target


def test_gps_exception_cannot_be_decided_without_a_designation(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, admin = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    requested = exceptions.request_gps_exception(
        db_session, courier, order.id, reason="GPS does not lock inside the mall"
    )
    assert requested.status == "pending"

    with pytest.raises(HTTPException) as failure:
        exceptions.decide_gps_exception(
            db_session, admin, requested.id, decision="approved", note=None
        )
    assert failure.value.status_code == 403
    assert (
        db_session.scalar(
            select(func.count(DeliveryGpsExceptionAuthorization.user_id))
        )
        == 0
    )


def test_courier_can_never_approve_their_own_gps_exception(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    requested = exceptions.request_gps_exception(
        db_session, courier, order.id, reason="No GPS lock"
    )
    with pytest.raises(HTTPException) as failure:
        exceptions.decide_gps_exception(
            db_session, courier, requested.id, decision="approved", note=None
        )
    assert failure.value.status_code == 403


def test_administrator_cannot_designate_themselves(db_session: Session) -> None:
    _, _, _, _, _, _, _, admin = _context(db_session)
    with pytest.raises(HTTPException) as failure:
        exceptions.grant_gps_exception_authority(
            db_session, admin, target_user_id=admin.id, reason="Self designation"
        )
    assert failure.value.status_code == 403


def test_designated_administrator_approves_and_it_is_not_location_evidence(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, admin = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    requester = _user(db_session, _role(db_session, "admin"))
    approver = _authorized_admin(db_session, requester)

    requested = exceptions.request_gps_exception(
        db_session, courier, order.id, reason="Device cannot report speed"
    )
    approved = exceptions.decide_gps_exception(
        db_session,
        approver,
        requested.id,
        decision="approved",
        note="Verified by phone",
    )
    assert approved.status == "approved"
    assert approved.decided_by_user_id == approver.id

    payload = tracking.get_delivery(db_session, courier, order.id)
    assert payload.gps_exception is not None
    assert payload.gps_exception.status == "approved"
    # The approval is a permission, not a position: no fix was created.
    assert payload.latest_location is None
    assert payload.ping_count == 0
    order_row = db_session.get(Order, order.id)
    assert order_row is not None and order_row.status == "out_for_delivery"

    # A second, different decision is refused.
    with pytest.raises(HTTPException) as conflict:
        exceptions.decide_gps_exception(
            db_session, approver, requested.id, decision="rejected", note="Too late"
        )
    assert conflict.value.status_code == 409


def test_rejection_requires_a_note_and_allows_a_new_request(
    db_session: Session,
) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    requester = _user(db_session, _role(db_session, "admin"))
    approver = _authorized_admin(db_session, requester)
    requested = exceptions.request_gps_exception(
        db_session, courier, order.id, reason="No GPS"
    )
    with pytest.raises(HTTPException) as failure:
        exceptions.decide_gps_exception(
            db_session, approver, requested.id, decision="rejected", note=None
        )
    assert failure.value.status_code == 422

    rejected = exceptions.decide_gps_exception(
        db_session, approver, requested.id, decision="rejected", note="Use the store"
    )
    assert rejected.status == "rejected"

    # A rejected exception no longer blocks a fresh request for the same order.
    fresh = exceptions.request_gps_exception(
        db_session, courier, order.id, reason="Retry after the storm"
    )
    assert fresh.id != requested.id
    assert fresh.status == "pending"


def test_gps_exception_requires_an_assigned_courier(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session, courier_count=2
    )
    assigned, other = couriers
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, assigned
    )
    with pytest.raises(HTTPException) as failure:
        exceptions.request_gps_exception(db_session, other, order.id, reason="No GPS")
    assert failure.value.status_code == 403


def test_gps_exception_designation_is_audited_and_revocable(
    db_session: Session,
) -> None:
    _, _, _, _, _, _, _, admin = _context(db_session)
    target = _user(db_session, _role(db_session, "admin"))
    exceptions.grant_gps_exception_authority(
        db_session, admin, target_user_id=target.id, reason="Ops backup"
    )
    assert (
        db_session.scalar(
            select(DeliveryGpsExceptionAuthorization.user_id).where(
                DeliveryGpsExceptionAuthorization.user_id == target.id
            )
        )
        == target.id
    )
    exceptions.revoke_gps_exception_authority(db_session, admin, target.id)
    assert (
        db_session.scalar(
            select(DeliveryGpsExceptionAuthorization.user_id).where(
                DeliveryGpsExceptionAuthorization.user_id == target.id
            )
        )
        is None
    )


def test_gps_exception_rows_never_store_coordinates(db_session: Session) -> None:
    branch, item, latitude, longitude, customer, staff, couriers, _ = _context(
        db_session
    )
    courier = couriers[0]
    order = _in_transit(
        db_session, branch, item, latitude, longitude, customer, staff, courier
    )
    exceptions.request_gps_exception(db_session, courier, order.id, reason="No GPS")
    row = db_session.scalar(
        select(DeliveryGpsException).where(DeliveryGpsException.order_id == order.id)
    )
    assert row is not None
    assert not hasattr(row, "latitude")
    assert not hasattr(row, "longitude")
    assert row.id == row.id and isinstance(row.id, uuid.UUID)
