"""Courier assignment and courier GPS tracking for test orders.

The order status machine stays authoritative in ``app.services.orders``. This
module adds the missing delivery stage (assign courier -> pickup -> tracked
breadcrumbs -> delivery) and records every step as an ``order_events`` row so
the customer timeline is complete.

Every function is gated to the disposable test database, exactly like the rest
of the order lifecycle.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import (
    get_delivery_address_tolerance_m,
    get_delivery_tracking_mode,
)
from app.models.catalog import Branch
from app.models.courier import CourierOffer
from app.models.delivery import OrderDelivery, OrderLocationPing
from app.models.delivery_exceptions import (
    DeliveryFailure,
    DeliveryGpsException,
    DeliveryLocationException,
)
from app.models.identity import User
from app.models.orders import Order, OrderEvent, OrderItem
from app.schemas.delivery_exceptions import (
    DeliveryFailureSummary,
    DeliveryGpsExceptionSummary,
    DeliveryLocationExceptionSummary,
    DeliveryProximitySummary,
)
from app.schemas.delivery_tracking import (
    CourierLocationRequest,
    CourierSummary,
    DeliveryLocation,
    DeliveryPing,
    DeliveryTrackingResponse,
)
from app.services import courier_ops
from app.services import delivery_idempotency as idempotency
from app.services.authorization import AuthorizationDenied, require_store_permission
from app.services.customer_notifications import record_order_notification
from app.services.finance.policy import NotFound, PolicyRequired
from app.services.finance.service import FinanceService
from app.services.loyalty import service as loyalty_service
from app.services.orders import (
    _STATUS_TRANSITIONS,
    _require_test_database,
    require_customer,
)
from app.services.rate_limit import enforce_courier_accept_limits
from app.services.throttling import acquire_transaction_locks
from app.services.whatsapp_notifications import schedule_order_event

_ASSIGNABLE_STATUSES = frozenset({"accepted", "preparing", "ready"})
_OPEN_STATES = frozenset({"assigned", "picked_up"})
# Orders whose courier may still report positions. Terminal states (delivered,
# cancelled, rejected) must not keep growing the tracking trail.
_TRACKABLE_STATUSES = frozenset({"accepted", "preparing", "ready", "out_for_delivery"})
# A device clock can drift, but a far-future fix would block every later fix
# (the trail only moves forward), so anything beyond this skew is refused.
_MAX_FUTURE_SKEW = timedelta(minutes=2)
# A fix older than this is a queued report flushed after the fact, not a live
# position; accepting it would rewind the trail or fabricate distance.
_MAX_FIX_AGE = timedelta(minutes=10)

# Server-side write budget for location reports.
#
# Sizing (not arbitrary): a foreground tracking client posts one fix per ~10 s
# while the delivery is active (6/min), and a courier rarely carries more than
# three live orders at once, so 30 accepted fixes/minute/courier leaves headroom
# while capping a single account at half a row per second. The per-delivery
# ceiling (5,000) bounds the table even if a device retries forever: it is ~14 h
# at the per-minute ceiling. Both are module constants so the owner can tune
# them without touching the logic, and so tests can exercise the enforcement.
COURIER_PING_LIMIT = 30
COURIER_PING_WINDOW = timedelta(minutes=1)
MAX_PINGS_PER_DELIVERY = 5_000

# Remaining distance and ETA
# --------------------------
# The remaining distance is the great-circle distance from the courier's last
# accepted fix to the customer's delivery point (PostGIS ``ST_DistanceSphere``
# uses the same mean Earth radius). SOFRA has no approved routing provider, so
# this is not a road distance and the response says so through ``eta_basis``.
#
# The ETA extrapolates the courier's *observed* speed from server-recorded data
# only (cumulative tracked distance over time since pickup/assignment); a
# client-supplied speed is never accepted. Two guards keep it honest:
#   * no ETA until at least ``_ETA_MIN_MOVEMENT_M`` metres were tracked over at
#     least ``_ETA_MIN_SAMPLE_S`` seconds - otherwise there is no speed at all;
#   * the observed speed is clamped to a plausible urban range, so a stale trail
#     or a reassignment that kept the cumulative total cannot yield an absurd
#     estimate.
EARTH_RADIUS_M = 6_371_008.8
_ETA_MIN_MOVEMENT_M = 50
_ETA_MIN_SAMPLE_S = 60
_ETA_MIN_SPEED_KMH = 8.0
_ETA_MAX_SPEED_KMH = 60.0
ETA_BASIS_OBSERVED_SPEED = "observed_speed_straight_line"
ETA_BASIS_NO_LOCATION = "no_courier_location"
ETA_BASIS_NO_DESTINATION = "no_delivery_destination"
ETA_BASIS_INSUFFICIENT = "insufficient_movement"
ETA_BASIS_TRIP_FINISHED = "trip_finished"


def _tracking_mode() -> str:
    return get_delivery_tracking_mode()


def _require_tracking_mode(session: Session) -> None:
    """Enforce the test/live database rules for the active tracking mode.

    ``disabled`` is already rejected at the route layer; here we only have to
    keep the disposable-database invariant for ``test`` mode and refuse test
    data in ``live`` mode.
    """
    mode = _tracking_mode()
    if mode == "disabled":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Delivery tracking is disabled.",
        )
    if mode == "test":
        _require_test_database(session)
    # ``live`` accepts any database; test-data rejection happens per order.


def _live_rejects_test_order(order: Order) -> None:
    if _tracking_mode() != "live":
        return
    if getattr(order, "is_test_order", False):
        raise _conflict("Live delivery tracking does not accept test orders.")


def _conflict(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)


def _forbidden(detail: str = "Insufficient permissions.") -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def _is_admin(user: User) -> bool:
    return user.global_role is not None and user.global_role.key == "admin"


def _is_courier(user: User) -> bool:
    return user.global_role is not None and user.global_role.key == "courier"


def _order_for_update(session: Session, order_id: uuid.UUID) -> Order:
    order = session.scalar(select(Order).where(Order.id == order_id).with_for_update())
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


def _delivery_for_update(session: Session, order_id: uuid.UUID) -> OrderDelivery:
    delivery = session.scalar(
        select(OrderDelivery)
        .where(OrderDelivery.order_id == order_id)
        .with_for_update()
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="No courier is assigned.")
    return delivery


def _require_assigned_courier(delivery: OrderDelivery, actor: User) -> None:
    if _is_admin(actor):
        return
    # The assignment alone is not enough: a courier whose role was revoked must
    # lose the delivery immediately instead of keeping it until reassignment.
    if actor.id != delivery.courier_id or not _is_courier(actor):
        raise _forbidden("Only the assigned courier may update this delivery.")


def _enforce_ping_budget(
    session: Session, delivery: OrderDelivery, courier_id: uuid.UUID
) -> None:
    """Refuse location reports above the delivery and courier budgets.

    The counter lives in ``order_location_pings`` and the critical section is
    serialised with a transaction-scoped advisory lock, so the limit holds for
    every worker and process sharing the database - no in-memory state and no
    new dependency (the project has no Redis).
    """
    if delivery.ping_count >= MAX_PINGS_PER_DELIVERY:
        raise _conflict("This delivery reached its tracking limit.")
    acquire_transaction_locks(session, [f"delivery:ping:{courier_id}"])
    recent, oldest = session.execute(
        select(
            func.count(OrderLocationPing.id),
            func.min(OrderLocationPing.received_at),
        ).where(
            OrderLocationPing.courier_id == courier_id,
            OrderLocationPing.received_at >= func.now() - COURIER_PING_WINDOW,
        )
    ).one()
    if int(recent or 0) < COURIER_PING_LIMIT:
        return
    retry_after = int(COURIER_PING_WINDOW.total_seconds())
    if oldest is not None:
        retry_after = max(
            1,
            math.ceil(
                (
                    oldest + COURIER_PING_WINDOW - datetime.now(timezone.utc)
                ).total_seconds()
            ),
        )
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many location reports. Retry after the indicated delay.",
        headers={"Retry-After": str(retry_after)},
    )


def _event(
    session: Session,
    order: Order,
    actor: User,
    actor_type: str,
    event_type: str,
    previous_status: str,
    new_status: str,
    reason: str | None = None,
) -> None:
    session.add(
        OrderEvent(
            order_id=order.id,
            actor_user_id=actor.id,
            actor_type=actor_type,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            reason=reason,
            created_at=func.clock_timestamp(),
        )
    )


def _transition(
    session: Session,
    order: Order,
    actor: User,
    new_status: str,
    *,
    actor_type: str,
    event_type: str,
    reason: str | None = None,
) -> None:
    if new_status not in _STATUS_TRANSITIONS[order.status]:
        raise _conflict(
            f"Transition from '{order.status}' to '{new_status}' is not allowed."
        )
    previous_status = order.status
    order.status = new_status
    if new_status == "delivered":
        loyalty_service.earn_for_order(session, order, actor_user_id=actor.id)
        # Commission accrual is idempotent (one accrual per order). Missing rule
        # is not a delivery blocker; other failures must not silently lose money:
        # raise so the caller can retry (idempotent delivery completion).
        try:
            FinanceService(session, actor=actor.id.hex).accrue_commission(order.id)
        except (PolicyRequired, NotFound):
            # No active matching rule configured — nothing to accrue.
            pass
    _event(
        session,
        order,
        actor,
        actor_type,
        event_type,
        previous_status,
        new_status,
        reason,
    )


def _notify_customer(
    session: Session, order: Order, event_type: str, variables: dict[str, str]
) -> None:
    """Buffer the customer notification for the current transaction.

    Uses the same idempotency key as the store status path, so a status change
    reported by two paths still produces one message.
    """
    customer = session.get(User, order.customer_id)
    if customer is None:  # pragma: no cover - FK guarantees the row
        return
    schedule_order_event(
        session,
        event_type,
        order_id=str(order.id),
        recipient_phone=customer.phone_e164,
        variables=variables,
        idempotency_key=f"order-status:{order.id}:{order.status}",
    )
    record_order_notification(
        session,
        order=order,
        event_type=event_type,
        status_value=order.status,
        dedupe_key=f"order-status:{order.id}:{order.status}",
    )


def _courier_summary(session: Session, courier_id: uuid.UUID) -> CourierSummary:
    courier = session.scalar(select(User).where(User.id == courier_id))
    if courier is None:  # pragma: no cover - FK guarantees the row
        raise HTTPException(status_code=500, detail="The courier is unavailable.")
    return CourierSummary.model_validate(courier)


def _delivery_pings(
    session: Session, order_id: uuid.UUID, history: int
) -> list[OrderLocationPing]:
    return list(
        session.scalars(
            select(OrderLocationPing)
            .where(OrderLocationPing.order_id == order_id)
            .order_by(OrderLocationPing.recorded_at.desc(), OrderLocationPing.id.desc())
            .limit(max(1, min(history, 100)))
        ).all()
    )


def great_circle_distance_m(
    latitude_1: float, longitude_1: float, latitude_2: float, longitude_2: float
) -> int:
    """Great-circle distance in metres on the mean Earth sphere.

    Matches the sphere radius PostGIS ``ST_DistanceSphere`` uses for the tracked
    segments, so "distance driven" and "distance remaining" are comparable.
    """
    phi_1 = math.radians(latitude_1)
    phi_2 = math.radians(latitude_2)
    delta_phi = phi_2 - phi_1
    delta_lambda = math.radians(longitude_2 - longitude_1)
    haversine = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi_1) * math.cos(phi_2) * math.sin(delta_lambda / 2) ** 2
    )
    central_angle = 2 * math.asin(min(1.0, math.sqrt(haversine)))
    return int(round(EARTH_RADIUS_M * central_angle))


def estimate_remaining(
    order: Order, delivery: OrderDelivery
) -> tuple[int | None, int | None, str]:
    """Return ``(remaining_distance_m, eta_minutes, eta_basis)``.

    Both values are ``None`` when there is nothing trustworthy to report; the
    basis string always explains which case applied.
    """
    if delivery.state == "delivered":
        # The trip is over: a live ETA would be a claim about a finished delivery.
        return 0, None, ETA_BASIS_TRIP_FINISHED
    if delivery.state == "cancelled":
        return None, None, ETA_BASIS_TRIP_FINISHED
    if delivery.last_latitude is None or delivery.last_longitude is None:
        return None, None, ETA_BASIS_NO_LOCATION
    if order.latitude is None or order.longitude is None:
        return None, None, ETA_BASIS_NO_DESTINATION
    remaining_m = great_circle_distance_m(
        float(delivery.last_latitude),
        float(delivery.last_longitude),
        float(order.latitude),
        float(order.longitude),
    )
    started_at = delivery.picked_up_at or delivery.assigned_at
    last_fix_at = delivery.last_location_at
    tracked_m = delivery.cumulative_distance_m
    if started_at is None or last_fix_at is None or tracked_m < _ETA_MIN_MOVEMENT_M:
        return remaining_m, None, ETA_BASIS_INSUFFICIENT
    elapsed_s = (last_fix_at - started_at).total_seconds()
    if elapsed_s < _ETA_MIN_SAMPLE_S:
        return remaining_m, None, ETA_BASIS_INSUFFICIENT
    speed_kmh = (tracked_m / elapsed_s) * 3.6
    speed_kmh = min(_ETA_MAX_SPEED_KMH, max(_ETA_MIN_SPEED_KMH, speed_kmh))
    if remaining_m == 0:
        return 0, 0, ETA_BASIS_OBSERVED_SPEED
    metres_per_minute = speed_kmh * 1000 / 60
    return (
        remaining_m,
        max(1, math.ceil(remaining_m / metres_per_minute)),
        ETA_BASIS_OBSERVED_SPEED,
    )


def proximity(order: Order, delivery: OrderDelivery) -> dict:
    """Measure how far the hand-over is from the address the customer chose.

    The distance is the great-circle distance between the last *accepted*
    courier fix and the order's delivery point - the same measure the response
    already exposes as ``remaining_distance_m``. The verdict compares it with
    ``SOFRA_DELIVERY_ADDRESS_TOLERANCE_M``; while that policy is unapproved the
    verdict is ``unknown`` rather than an invented radius.
    """
    tolerance_m = get_delivery_address_tolerance_m()
    distance_m: int | None = None
    if (
        delivery.last_latitude is not None
        and delivery.last_longitude is not None
        and order.latitude is not None
        and order.longitude is not None
    ):
        distance_m = great_circle_distance_m(
            float(delivery.last_latitude),
            float(delivery.last_longitude),
            float(order.latitude),
            float(order.longitude),
        )
    if tolerance_m is None or distance_m is None:
        return {
            "state": "unknown",
            "distance_m": distance_m,
            "tolerance_m": tolerance_m,
        }
    return {
        "state": "within" if distance_m <= tolerance_m else "outside",
        "distance_m": distance_m,
        "tolerance_m": tolerance_m,
    }


@dataclass(frozen=True)
class _DeliveryExtras:
    """Additive delivery-exception state attached to every tracking response."""

    failure: DeliveryFailure | None = None
    location_exception: DeliveryLocationException | None = None
    gps_exception: DeliveryGpsException | None = None
    branch_latitude: Decimal | None = None
    branch_longitude: Decimal | None = None
    branch_name: str | None = None


_NO_EXTRAS = _DeliveryExtras()


def _load_extras(
    session: Session, order_ids: list[uuid.UUID]
) -> dict[uuid.UUID, _DeliveryExtras]:
    """Load failure, exception and GPS state for a page of deliveries.

    Three queries regardless of page size, for the same reason the listing
    prefetches its newest fix and item counts: the courier list must stay a
    fixed number of round trips.
    """
    if not order_ids:
        return {}
    failures = {
        row.order_id: row
        for row in session.scalars(
            select(DeliveryFailure).where(DeliveryFailure.order_id.in_(order_ids))
        ).all()
    }
    location_exceptions: dict[uuid.UUID, DeliveryLocationException] = {}
    for row in session.scalars(
        select(DeliveryLocationException)
        .where(DeliveryLocationException.order_id.in_(order_ids))
        .order_by(
            DeliveryLocationException.order_id,
            DeliveryLocationException.created_at.desc(),
        )
    ).all():
        location_exceptions.setdefault(row.order_id, row)
    gps_exceptions: dict[uuid.UUID, DeliveryGpsException] = {}
    for row in session.scalars(
        select(DeliveryGpsException)
        .where(
            DeliveryGpsException.order_id.in_(order_ids),
            DeliveryGpsException.status.in_(("pending", "approved")),
        )
        .order_by(
            DeliveryGpsException.order_id,
            DeliveryGpsException.requested_at.desc(),
        )
    ).all():
        gps_exceptions.setdefault(row.order_id, row)
    branch_rows = session.execute(
        select(
            Order.branch_id,
            func.ST_Y(Branch.location),
            func.ST_X(Branch.location),
            Branch.name,
        )
        .join(Branch, Branch.id == Order.branch_id)
        .where(Order.id.in_(order_ids))
    ).all()
    branch_points: dict[
        uuid.UUID, tuple[Decimal | None, Decimal | None, str | None]
    ] = {}
    for order_branch_id, lat, lng, bname in branch_rows:
        branch_points[order_branch_id] = (
            Decimal(str(lat)) if lat is not None else None,
            Decimal(str(lng)) if lng is not None else None,
            bname,
        )
    order_branch = {
        row.id: row.branch_id
        for row in session.scalars(select(Order).where(Order.id.in_(order_ids))).all()
    }
    return {
        order_id: _DeliveryExtras(
            failure=failures.get(order_id),
            location_exception=location_exceptions.get(order_id),
            gps_exception=gps_exceptions.get(order_id),
            branch_latitude=branch_points.get(
                order_branch.get(order_id), (None, None, None)
            )[0],
            branch_longitude=branch_points.get(
                order_branch.get(order_id), (None, None, None)
            )[1],
            branch_name=branch_points.get(
                order_branch.get(order_id), (None, None, None)
            )[2],
        )
        for order_id in order_ids
    }


def _item_count(session: Session, order_id: uuid.UUID) -> int:
    return int(
        session.scalar(
            select(func.coalesce(func.sum(OrderItem.quantity), 0)).where(
                OrderItem.order_id == order_id
            )
        )
        or 0
    )


def _tracking_payload(
    order: Order,
    delivery: OrderDelivery,
    courier: CourierSummary,
    pings: list[OrderLocationPing],
    item_count: int,
    extras: _DeliveryExtras | None = None,
) -> DeliveryTrackingResponse:
    """Build the response from already-loaded parts (pings oldest first)."""
    ordered = list(reversed(pings))
    latest = ordered[-1] if ordered else None
    remaining_m, eta_minutes, eta_basis = estimate_remaining(order, delivery)
    extra = extras or _NO_EXTRAS
    failure = extra.failure
    location_exception = extra.location_exception
    gps_exception = extra.gps_exception
    return DeliveryTrackingResponse(
        order_id=order.id,
        order_status=order.status,
        state=delivery.state,  # type: ignore[arg-type]
        courier=courier,
        assigned_at=delivery.assigned_at,
        accepted_at=delivery.accepted_at,
        picked_up_at=delivery.picked_up_at,
        delivered_at=delivery.delivered_at,
        latest_location=(
            DeliveryLocation(
                latitude=latest.latitude,
                longitude=latest.longitude,
                accuracy_m=latest.accuracy_m,
                recorded_at=latest.recorded_at,
            )
            if latest is not None
            else None
        ),
        cumulative_distance_m=delivery.cumulative_distance_m,
        ping_count=delivery.ping_count,
        pings=[
            DeliveryPing(
                latitude=ping.latitude,
                longitude=ping.longitude,
                accuracy_m=ping.accuracy_m,
                segment_distance_m=ping.segment_distance_m,
                cumulative_distance_m=ping.cumulative_distance_m,
                recorded_at=ping.recorded_at,
            )
            for ping in ordered
        ],
        delivery_address=order.delivery_address,
        delivery_latitude=order.latitude,
        delivery_longitude=order.longitude,
        branch_latitude=extra.branch_latitude,
        branch_longitude=extra.branch_longitude,
        branch_name=extra.branch_name,
        total=order.total,
        currency=order.currency,
        item_count=item_count,
        remaining_distance_m=remaining_m,
        estimated_minutes_remaining=eta_minutes,
        eta_basis=eta_basis,
        failure=(
            DeliveryFailureSummary(
                reason=failure.reason,
                note=failure.note,
                status=failure.status,
                reported_at=failure.reported_at,
                reviewed_at=failure.reviewed_at,
                review_note=failure.review_note,
            )
            if failure is not None
            else None
        ),
        proximity=DeliveryProximitySummary(**proximity(order, delivery)),
        location_exception=(
            DeliveryLocationExceptionSummary(
                id=location_exception.id,
                reason=location_exception.reason,
                note=location_exception.note,
                distance_m=location_exception.distance_m,
                proximity_state=location_exception.proximity_state,
                created_at=location_exception.created_at,
            )
            if location_exception is not None
            else None
        ),
        gps_exception=(
            DeliveryGpsExceptionSummary(
                id=gps_exception.id,
                status=gps_exception.status,
                reason=gps_exception.reason,
                requested_at=gps_exception.requested_at,
                decided_at=gps_exception.decided_at,
            )
            if gps_exception is not None
            else None
        ),
    )


def _tracking_response(
    session: Session, order: Order, delivery: OrderDelivery, *, history: int = 20
) -> DeliveryTrackingResponse:
    return _tracking_payload(
        order,
        delivery,
        _courier_summary(session, delivery.courier_id),
        _delivery_pings(session, order.id, history),
        _item_count(session, order.id),
        _load_extras(session, [order.id]).get(order.id, _NO_EXTRAS),
    )


def _assign_to_courier(
    session: Session,
    *,
    actor: User,
    order: Order,
    courier_id: uuid.UUID,
) -> DeliveryTrackingResponse:
    courier = session.scalar(
        select(User).options(joinedload(User.global_role)).where(User.id == courier_id)
    )
    if courier is None or courier.status != "active" or not _is_courier(courier):
        raise HTTPException(
            status_code=422,
            detail="The selected user is not an active courier.",
        )
    # Assignment is the store-side act of issuing an offer. An offline courier,
    # or one whose COD cash balance is latched at the ceiling, cannot receive a
    # new one. Existing accepted/picked-up tasks are never touched here.
    courier_ops.assert_can_receive_offer(session, courier)
    delivery = session.scalar(
        select(OrderDelivery)
        .where(OrderDelivery.order_id == order.id)
        .with_for_update()
    )
    if delivery is not None and delivery.state == "delivered":
        raise _conflict("This order was already delivered.")
    reassigned_from: uuid.UUID | None = None
    if delivery is None:
        delivery = OrderDelivery(
            order_id=order.id,
            courier_id=courier_id,
            assigned_by_user_id=actor.id,
            state="assigned",
            assigned_at=datetime.now(timezone.utc),
        )
        session.add(delivery)
    else:
        if delivery.state == "cancelled":
            # A cancelled delivery belongs to a closed order and is never revived.
            raise _conflict("This delivery was cancelled and cannot be revived.")
        if delivery.state == "picked_up":
            raise _conflict(
                "The courier already picked up this order; "
                "the delivery cannot be reassigned."
            )
        if delivery.courier_id == courier_id:
            raise _conflict("A courier is already assigned to this order.")
        # Re-assignment before pickup: the same trip continues with a different
        # courier. The recorded trail (distance and ping totals) is kept so the
        # audit of what happened is not lost; only the "last fix" anchor is
        # cleared, because a segment from the previous courier's position to the
        # new one would be phantom distance.
        reassigned_from = delivery.courier_id
        delivery.courier_id = courier_id
        delivery.assigned_by_user_id = actor.id
        delivery.assigned_at = datetime.now(timezone.utc)
        delivery.last_latitude = None
        delivery.last_longitude = None
        # A new courier must acknowledge the task themselves.
        delivery.accepted_at = None
        delivery.accepted_by_user_id = None
    _event(
        session,
        order,
        actor,
        "admin" if _is_admin(actor) else "store",
        "courier_assigned",
        order.status,
        order.status,
        reason=(
            f"courier:{courier_id}"
            if reassigned_from is None
            else f"courier:{courier_id};reassigned_from:{reassigned_from}"
        ),
    )
    session.flush()
    courier_ops.create_offer_for_assignment(
        session, order=order, courier=courier, actor=actor
    )
    return _tracking_response(session, order, delivery)


def assign_courier(
    session: Session, actor: User, order_id: uuid.UUID, courier_id: uuid.UUID
) -> DeliveryTrackingResponse:
    _require_tracking_mode(session)
    order = _order_for_update(session, order_id)
    _live_rejects_test_order(order)
    try:
        require_store_permission(session, actor, order.store_id, "orders.manage")
    except AuthorizationDenied as exc:
        raise _forbidden() from exc
    if order.status not in _ASSIGNABLE_STATUSES:
        raise _conflict(
            "A courier can be assigned only to an accepted, preparing or ready order."
        )
    return _assign_to_courier(session, actor=actor, order=order, courier_id=courier_id)


def dispatch_courier(
    session: Session, actor: User, order_id: uuid.UUID
) -> DeliveryTrackingResponse:
    """Auto-dispatch an order to the next eligible courier.

    This distributes the delivery offer by selecting the highest-priority
    eligible courier (online, not wallet-blocked, fair least-recently-assigned
    order) and creating the normal pending offer. If the courier rejects or the
    offer expires, the existing redistribution logic advances to the next
    eligible courier.
    """
    _require_tracking_mode(session)
    order = _order_for_update(session, order_id)
    _live_rejects_test_order(order)
    try:
        require_store_permission(session, actor, order.store_id, "orders.manage")
    except AuthorizationDenied as exc:
        raise _forbidden() from exc
    if order.status not in _ASSIGNABLE_STATUSES:
        raise _conflict(
            "A courier can be assigned only to an accepted, preparing or ready order."
        )
    candidates = courier_ops.eligible_courier_ids_for_redistribution(
        session, order_id=order.id, exclude_courier_ids=set()
    )
    if not candidates:
        raise _conflict("No eligible courier is available for dispatch.")
    return _assign_to_courier(
        session, actor=actor, order=order, courier_id=candidates[0]
    )


def _offer_for_update(
    session: Session, order_id: uuid.UUID, courier_id: uuid.UUID
) -> CourierOffer | None:
    return session.scalar(
        select(CourierOffer)
        .where(
            CourierOffer.order_id == order_id,
            CourierOffer.courier_id == courier_id,
            CourierOffer.status.in_(("pending", "accepted")),
        )
        .order_by(CourierOffer.created_at.desc())
        .with_for_update()
    )


def _require_online_courier(session: Session, courier: User) -> None:
    """Acceptance needs the courier to still be available.

    Going offline after an offer arrives stops the acceptance; it does not
    cancel any task that was already accepted or picked up.
    """
    profile = courier_ops.get_or_create_profile(session, courier.id, lock=True)
    if profile.availability != "online" or courier.status != "active":
        raise _conflict(
            "The courier is offline and cannot accept new offers."
        )


def _accept(
    session: Session,
    actor: User,
    order: Order,
    delivery: OrderDelivery,
    offer: CourierOffer | None,
) -> DeliveryTrackingResponse:
    if not _is_courier(actor) or actor.id != delivery.courier_id:
        raise _forbidden("Only the assigned courier may accept this delivery.")
    if delivery.state != "assigned":
        raise _conflict("Only a delivery awaiting pickup can be accepted.")
    if order.cancel_request_status == "pending":
        raise _conflict("Resolve the pending cancellation request before accepting.")
    if offer is not None and offer.courier_id != actor.id:
        raise _conflict("This offer was issued to another courier.")
    if delivery.accepted_at is not None:
        if delivery.accepted_by_user_id == actor.id:
            if offer is not None and offer.status == "pending":
                courier_ops.mark_offer_accepted(session, offer, delivery)
            return _tracking_response(session, order, delivery)
        raise _conflict("This delivery has already been accepted.")
    _require_online_courier(session, actor)
    enforce_courier_accept_limits(session, actor.id)
    delivery.accepted_at = datetime.now(timezone.utc)
    delivery.accepted_by_user_id = actor.id
    if offer is not None:
        courier_ops.mark_offer_accepted(session, offer, delivery)
    _event(
        session,
        order,
        actor,
        "courier",
        "courier_accepted",
        order.status,
        order.status,
    )
    session.flush()
    return _tracking_response(session, order, delivery)


def accept_delivery(
    session: Session, actor: User, order_id: uuid.UUID
) -> DeliveryTrackingResponse:
    """The assigned courier acknowledges the task.

    Idempotent: a retried acceptance returns the recorded state. Only the
    currently assigned courier may accept, and only while the task is still
    awaiting pickup, so two couriers can never both own the same task. A
    reassignment clears the acknowledgement and issues a new explicit offer.
    """
    _require_tracking_mode(session)
    order = _order_for_update(session, order_id)
    _live_rejects_test_order(order)
    delivery = _delivery_for_update(session, order_id)
    offer = _offer_for_update(session, order_id, delivery.courier_id)
    return _accept(session, actor, order, delivery, offer)


def accept_offer(
    session: Session, actor: User, offer_id: uuid.UUID
) -> DeliveryTrackingResponse:
    """Accept a specific offer atomically.

    The offer row is the concurrency boundary: the same offer can move from
    pending to accepted once, and only its addressed courier may do so.
    """
    _require_tracking_mode(session)
    if not _is_courier(actor):
        raise _forbidden("A courier account is required.")
    located = session.scalar(
        select(CourierOffer).where(CourierOffer.id == offer_id)
    )
    if located is None or located.courier_id != actor.id:
        # Do not reveal another courier's offer id.
        raise HTTPException(status_code=404, detail="Offer not found.")
    order = _order_for_update(session, located.order_id)
    _live_rejects_test_order(order)
    delivery = _delivery_for_update(session, located.order_id)
    offer = session.scalar(
        select(CourierOffer).where(CourierOffer.id == offer_id).with_for_update()
    )
    if offer is None or offer.courier_id != actor.id:
        raise HTTPException(status_code=404, detail="Offer not found.")
    if offer.status == "accepted":
        if delivery.accepted_by_user_id == actor.id:
            return _tracking_response(session, order, delivery)
        raise _conflict("This offer has already been accepted.")
    if offer.status != "pending":
        raise _conflict("This offer is no longer available.")
    return _accept(session, actor, order, delivery, offer)


def sweep_expired_offer_redistributions(session: Session, *, limit: int = 20) -> int:
    """Expire stale offers and attempt deterministic redistribution."""
    expired_order_ids = courier_ops.expire_stale_pending_offers(session)
    redistributed = 0
    for order_id in expired_order_ids[:limit]:
        order = session.scalar(select(Order).where(Order.id == order_id).with_for_update())
        if order is None:
            continue
        _live_rejects_test_order(order)
        delivery = session.scalar(
            select(OrderDelivery).where(OrderDelivery.order_id == order_id).with_for_update()
        )
        if delivery is None:
            continue
        # find the courier whose offer just expired (latest expired)
        expired_offer = session.scalar(
            select(CourierOffer)
            .where(CourierOffer.order_id == order_id, CourierOffer.status == "expired")
            .order_by(CourierOffer.responded_at.desc())
        )
        if expired_offer is None:
            continue
        actor = session.scalar(select(User).where(User.id == expired_offer.courier_id))
        if actor is None:
            continue
        result = _redistribute_delivery_after_offer_failure(
            session,
            actor=actor,
            order=order,
            delivery=delivery,
            failed_courier_id=expired_offer.courier_id,
        )
        if result.get("redistributed"):
            redistributed += 1
    if expired_order_ids:
        session.flush()
    return redistributed


def _redistribute_delivery_after_offer_failure(
    session: Session,
    *,
    actor: User,
    order: Order,
    delivery: OrderDelivery,
    failed_courier_id: uuid.UUID,
) -> dict:
    """Deterministically reassign a delivery after offer rejection/expiry.

    Safe, conservative: only before pickup/acceptance; excludes couriers with
    rejected/expired offers for the same order and the failed courier. If no
    eligible courier exists, delivery remains assigned/unaccepted for manual
    store/admin reassignment.
    """
    if delivery.state != "assigned" or delivery.accepted_at is not None:
        return {"redistributed": False}
    if order.status not in _ASSIGNABLE_STATUSES:
        return {"redistributed": False}

    excluded = {failed_courier_id}
    prior = session.scalars(
        select(CourierOffer).where(
            CourierOffer.order_id == order.id,
            CourierOffer.status.in_(("rejected", "expired")),
        )
    ).all()
    excluded.update(o.courier_id for o in prior)

    candidates = courier_ops.eligible_courier_ids_for_redistribution(
        session, order_id=order.id, exclude_courier_ids=excluded
    )
    if not candidates:
        return {"redistributed": False}

    next_courier_id = candidates[0]
    courier = session.scalar(
        select(User).options(joinedload(User.global_role)).where(User.id == next_courier_id)
    )
    if courier is None or not _is_courier(courier) or courier.status != "active":
        return {"redistributed": False}

    # Reassign using the same safe pattern as store reassignment before pickup.
    reassigned_from = delivery.courier_id
    if reassigned_from == next_courier_id:
        return {"redistributed": False}
    delivery.courier_id = next_courier_id
    delivery.assigned_by_user_id = actor.id
    delivery.assigned_at = datetime.now(timezone.utc)
    delivery.last_latitude = None
    delivery.last_longitude = None
    delivery.accepted_at = None
    delivery.accepted_by_user_id = None

    _event(
        session,
        order,
        actor,
        "courier",
        "courier_assigned",
        order.status,
        order.status,
        reason=f"courier:{next_courier_id};reassigned_from:{reassigned_from};reason:offer_failed",
    )
    session.flush()
    courier_ops.create_offer_for_assignment(
        session, order=order, courier=courier, actor=actor
    )
    session.flush()
    return {"redistributed": True, "courier_id": str(next_courier_id)}


def reject_offer(
    session: Session, actor: User, offer_id: uuid.UUID
) -> dict:
    """Reject a pending offer addressed to the authenticated courier.

    The offer moves to rejected and can never be accepted again. If the delivery
    is still assigned and not yet accepted, it remains assigned for store/admin
    reassignment; the courier is no longer shown this pending offer.
    """
    _require_tracking_mode(session)
    if not _is_courier(actor):
        raise _forbidden("A courier account is required.")
    located = session.scalar(select(CourierOffer).where(CourierOffer.id == offer_id))
    if located is None or located.courier_id != actor.id:
        raise HTTPException(status_code=404, detail="Offer not found.")
    order = _order_for_update(session, located.order_id)
    _live_rejects_test_order(order)
    delivery = _delivery_for_update(session, located.order_id)
    offer = session.scalar(
        select(CourierOffer).where(CourierOffer.id == offer_id).with_for_update()
    )
    if offer is None or offer.courier_id != actor.id:
        raise HTTPException(status_code=404, detail="Offer not found.")
    if offer.status == "rejected":
        return {
            "id": offer.id,
            "order_id": offer.order_id,
            "status": offer.status,
            "responded_at": offer.responded_at,
        }
    if offer.status == "accepted":
        raise _conflict("This offer has already been accepted.")
    if offer.status != "pending":
        raise _conflict("This offer is no longer available.")
    if delivery.courier_id != actor.id:
        raise _conflict("This offer is no longer assigned to you.")
    if delivery.accepted_at is not None or delivery.state != "assigned":
        raise _conflict("Only an unaccepted assigned delivery can be rejected.")

    offer.status = "rejected"
    offer.responded_at = datetime.now(timezone.utc)
    session.flush()
    redistribution = _redistribute_delivery_after_offer_failure(
        session, actor=actor, order=order, delivery=delivery, failed_courier_id=actor.id
    )
    return {
        "id": offer.id,
        "order_id": offer.order_id,
        "status": offer.status,
        "responded_at": offer.responded_at,
        "redistributed": redistribution["redistributed"],
        "redistributed_courier_id": redistribution.get("courier_id"),
    }


def pickup_order(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    *,
    idempotency_key: str | None = None,
) -> DeliveryTrackingResponse:
    _require_tracking_mode(session)
    order = _order_for_update(session, order_id)
    _live_rejects_test_order(order)
    delivery = _delivery_for_update(session, order_id)
    _require_assigned_courier(delivery, actor)
    # Ownership is established before a replay is answered, so a recorded key
    # can never leak another courier's transition.
    key = idempotency.normalize_key(idempotency_key)
    payload = {
        "operation": idempotency.OPERATION_PICKUP,
        "order_id": str(order.id),
    }
    if (
        idempotency.begin(
            session,
            courier_id=delivery.courier_id,
            operation=idempotency.OPERATION_PICKUP,
            key=key,
            payload=payload,
        )
        is not None
    ):
        return _tracking_response(session, order, delivery).model_copy(
            update={"idempotent_replay": True}
        )
    if delivery.state != "assigned":
        raise _conflict("This delivery is not awaiting pickup.")
    if order.cancel_request_status == "pending":
        raise _conflict("Resolve the pending cancellation request before pickup.")
    _transition(
        session,
        order,
        actor,
        "out_for_delivery",
        actor_type="courier",
        event_type="courier_picked_up",
    )
    delivery.state = "picked_up"
    delivery.picked_up_at = datetime.now(timezone.utc)
    session.flush()
    idempotency.record(
        session,
        courier_id=delivery.courier_id,
        order_id=order.id,
        operation=idempotency.OPERATION_PICKUP,
        key=key,
        payload=payload,
        order_status=order.status,
        delivery_state=delivery.state,
    )
    session.flush()
    _notify_customer(
        session,
        order,
        "order_status_update",
        {"order_id": str(order.id), "status": order.status},
    )
    return _tracking_response(session, order, delivery)


def _haversine_m(
    session: Session,
    previous_latitude: Decimal,
    previous_longitude: Decimal,
    latitude: Decimal,
    longitude: Decimal,
) -> int:
    distance = session.scalar(
        select(
            func.ST_DistanceSphere(
                func.ST_SetSRID(
                    func.ST_MakePoint(previous_longitude, previous_latitude), 4326
                ),
                func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326),
            )
        )
    )
    return int(round(float(distance or 0)))


def record_location(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    payload: CourierLocationRequest,
) -> DeliveryTrackingResponse:
    _require_tracking_mode(session)
    order = session.scalar(select(Order).where(Order.id == order_id))
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    _live_rejects_test_order(order)
    delivery = _delivery_for_update(session, order_id)
    _require_assigned_courier(delivery, actor)
    if delivery.state not in _OPEN_STATES:
        raise _conflict("Location reports are accepted only for an active delivery.")
    if order.status not in _TRACKABLE_STATUSES:
        raise _conflict("Location reports are accepted only while the order is active.")
    now = datetime.now(timezone.utc)
    recorded_at = payload.recorded_at or now
    if recorded_at.tzinfo is None:
        recorded_at = recorded_at.replace(tzinfo=timezone.utc)
    if recorded_at - now > _MAX_FUTURE_SKEW:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The recorded time is too far in the future.",
        )
    if now - recorded_at > _MAX_FIX_AGE:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The recorded time is too old for a live position.",
        )
    _enforce_ping_budget(session, delivery, actor.id)
    last_location_at = delivery.last_location_at
    if last_location_at is not None and recorded_at <= last_location_at:
        # Out-of-order or replayed fix: keep the stored trail monotonic.
        raise _conflict("This location is older than the last recorded fix.")
    latitude = Decimal(str(payload.latitude))
    longitude = Decimal(str(payload.longitude))
    segment = 0
    if delivery.last_latitude is not None and delivery.last_longitude is not None:
        segment = _haversine_m(
            session,
            delivery.last_latitude,
            delivery.last_longitude,
            latitude,
            longitude,
        )
    cumulative = delivery.cumulative_distance_m + segment
    session.add(
        OrderLocationPing(
            order_id=order.id,
            courier_id=actor.id,
            latitude=latitude,
            longitude=longitude,
            accuracy_m=(
                Decimal(str(payload.accuracy_m))
                if payload.accuracy_m is not None
                else None
            ),
            segment_distance_m=segment,
            cumulative_distance_m=cumulative,
            recorded_at=recorded_at,
        )
    )
    delivery.last_latitude = latitude
    delivery.last_longitude = longitude
    delivery.last_location_at = recorded_at
    delivery.cumulative_distance_m = cumulative
    delivery.ping_count += 1
    _event(
        session,
        order,
        actor,
        "courier",
        "courier_location",
        order.status,
        order.status,
        reason=f"distance_m:{segment}",
    )
    session.flush()
    return _tracking_response(session, order, delivery)


def complete_delivery(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    reason: str | None,
    *,
    idempotency_key: str | None = None,
    location_exception_id: uuid.UUID | None = None,
    proof_type: str = "none",
    proof_reference: str | None = None,
) -> DeliveryTrackingResponse:
    _require_tracking_mode(session)
    order = _order_for_update(session, order_id)
    _live_rejects_test_order(order)
    delivery = _delivery_for_update(session, order_id)
    _require_assigned_courier(delivery, actor)
    key = idempotency.normalize_key(idempotency_key)
    payload = {
        "operation": idempotency.OPERATION_COMPLETE,
        "order_id": str(order.id),
        "reason": reason or "",
        "location_exception_id": (
            str(location_exception_id) if location_exception_id is not None else None
        ),
        "proof_type": proof_type,
        "proof_reference": proof_reference,
    }
    if (
        idempotency.begin(
            session,
            courier_id=delivery.courier_id,
            operation=idempotency.OPERATION_COMPLETE,
            key=key,
            payload=payload,
        )
        is not None
    ):
        return _tracking_response(session, order, delivery).model_copy(
            update={"idempotent_replay": True}
        )
    if location_exception_id is not None:
        recorded_exception = session.scalar(
            select(DeliveryLocationException).where(
                DeliveryLocationException.id == location_exception_id
            )
        )
        if (
            recorded_exception is None
            or recorded_exception.order_id != order.id
            or recorded_exception.courier_id != delivery.courier_id
        ):
            raise HTTPException(
                status_code=404,
                detail="Location exception not found for this delivery.",
            )
    if delivery.state == "delivered":
        # Idempotent retry: return the recorded delivery without a second event.
        return _tracking_response(session, order, delivery)
    if delivery.state == "delivery_failed":
        raise _conflict(
            "This delivery was reported as failed and cannot be completed."
        )
    if delivery.state != "picked_up":
        raise _conflict("The courier has not picked up this order yet.")
    if order.cancel_request_status == "pending":
        # Mirrors the store status endpoint: never close an order while its
        # cancellation request is undecided.
        raise _conflict(
            "Resolve the pending cancellation request before completing delivery."
        )
    event_reason = reason
    if location_exception_id is not None:
        event_reason = (
            f"{reason};location_exception:{location_exception_id}"
            if reason
            else f"location_exception:{location_exception_id}"
        )
    if proof_type and proof_type != "none":
        proof_part = f"proof:{proof_type}"
        if proof_reference:
            proof_part = f"{proof_part}:{proof_reference}"
        event_reason = f"{event_reason};{proof_part}" if event_reason else proof_part
    _transition(
        session,
        order,
        actor,
        "delivered",
        actor_type="courier",
        event_type="delivery_completed",
        reason=event_reason,
    )
    delivery.state = "delivered"
    delivery.delivered_at = datetime.now(timezone.utc)
    session.flush()
    idempotency.record(
        session,
        courier_id=delivery.courier_id,
        order_id=order.id,
        operation=idempotency.OPERATION_COMPLETE,
        key=key,
        payload=payload,
        order_status=order.status,
        delivery_state=delivery.state,
    )
    session.flush()
    _notify_customer(
        session,
        order,
        "order_status_update",
        {"order_id": str(order.id), "status": order.status},
    )
    return _tracking_response(session, order, delivery)


def list_courier_deliveries(
    session: Session, actor: User, limit: int = 20
) -> list[DeliveryTrackingResponse]:
    """Active deliveries assigned to the authenticated courier.

    Without this the courier has no way to discover the orders assigned to
    them: the assignment route is store-side and every other delivery route
    needs the order id that only this listing provides.
    """
    _require_tracking_mode(session)
    if not _is_courier(actor) and not _is_admin(actor):
        raise _forbidden("A courier account is required.")
    query = (
        select(OrderDelivery, Order)
        .join(Order, Order.id == OrderDelivery.order_id)
        .where(
            OrderDelivery.courier_id == actor.id,
            OrderDelivery.state.in_(tuple(_OPEN_STATES)),
        )
    )
    if _tracking_mode() == "live":
        query = query.where(Order.is_test_order.is_(False))
    rows = session.execute(
        query.order_by(OrderDelivery.assigned_at, OrderDelivery.id).limit(limit)
    ).all()
    if not rows:
        return []
    order_ids = [order.id for _, order in rows]
    courier_ids = {delivery.courier_id for delivery, _ in rows}
    couriers = {
        user.id: user
        for user in session.scalars(select(User).where(User.id.in_(courier_ids))).all()
    }
    # One DISTINCT ON query for the newest fix of every listed order and one
    # grouped query for item counts: the listing is a fixed number of queries
    # regardless of how many deliveries the courier holds.
    ranked_pings = (
        select(
            OrderLocationPing.id.label("ping_id"),
            func.row_number()
            .over(
                partition_by=OrderLocationPing.order_id,
                order_by=(
                    OrderLocationPing.recorded_at.desc(),
                    OrderLocationPing.id.desc(),
                ),
            )
            .label("rank"),
        )
        .where(OrderLocationPing.order_id.in_(order_ids))
        .subquery()
    )
    latest_pings = {
        ping.order_id: ping
        for ping in session.scalars(
            select(OrderLocationPing)
            .join(ranked_pings, OrderLocationPing.id == ranked_pings.c.ping_id)
            .where(ranked_pings.c.rank == 1)
        ).all()
    }
    item_counts = {
        order_id: int(total or 0)
        for order_id, total in session.execute(
            select(OrderItem.order_id, func.sum(OrderItem.quantity))
            .where(OrderItem.order_id.in_(order_ids))
            .group_by(OrderItem.order_id)
        ).all()
    }
    extras = _load_extras(session, order_ids)
    responses: list[DeliveryTrackingResponse] = []
    for delivery, order in rows:
        ping = latest_pings.get(order.id)
        responses.append(
            _tracking_payload(
                order,
                delivery,
                CourierSummary.model_validate(couriers[delivery.courier_id]),
                [ping] if ping is not None else [],
                item_counts.get(order.id, 0),
                extras.get(order.id, _NO_EXTRAS),
            )
        )
    return responses


def get_delivery(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    history: int = 20,
) -> DeliveryTrackingResponse:
    _require_tracking_mode(session)
    order = session.scalar(select(Order).where(Order.id == order_id))
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if _tracking_mode() == "live" and getattr(order, "is_test_order", False):
        # Hide existence in live mode, exactly like a foreign customer's delivery.
        raise HTTPException(status_code=404, detail="Order not found.")
    delivery = session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order_id)
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="No courier is assigned.")
    allowed = _is_admin(actor) or actor.id == delivery.courier_id
    if not allowed and actor.id == order.customer_id:
        allowed = True
    if not allowed:
        try:
            require_store_permission(session, actor, order.store_id, "orders.read")
            allowed = True
        except AuthorizationDenied:
            allowed = False
    if not allowed:
        # Hide existence of other customers' deliveries.
        raise HTTPException(status_code=404, detail="Order not found.")
    return _tracking_response(session, order, delivery, history=history)


__all__ = [
    "accept_delivery",
    "accept_offer",
    "estimate_remaining",
    "great_circle_distance_m",
    "assign_courier",
    "complete_delivery",
    "get_delivery",
    "list_courier_deliveries",
    "pickup_order",
    "record_location",
    "require_customer",
]
