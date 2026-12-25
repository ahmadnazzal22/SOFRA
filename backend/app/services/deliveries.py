"""Courier assignment, delivery lifecycle and privacy-scoped tracking.

Delivery state is independent from order and payment state. The courier owns
the physical hand-off transitions; a Store may assign/reassign only before the
order leaves the restaurant. Every transition is appended to delivery_events
and important order-affecting transitions are mirrored into order_events.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.identity import Role, User
from app.models.ordering import (
    ACTIVE_DELIVERY_STATUSES,
    TERMINAL_DELIVERY_STATUSES,
    Courier,
    CourierLocation,
    Delivery,
    DeliveryEvent,
)
from app.models.orders import Order
from app.schemas.ordering import (
    CourierCreateRequest,
    CourierDeliveryResponse,
    CourierLocationRequest,
    CourierResponse,
    DeliveryAssignRequest,
    DeliveryLocationResponse,
    DeliveryProofRequest,
    DeliveryProofResponse,
    DeliveryResponse,
    DeliveryStatusUpdateRequest,
    TrackingCourierResponse,
    TrackingResponse,
)
from app.services.authorization import AuthorizationDenied, require_store_permission
from app.services.orders import append_order_event

LOCATION_STALE_AFTER = timedelta(seconds=120)
_MAX_LOCATION_AGE = timedelta(minutes=10)
_MAX_FUTURE_SKEW = timedelta(minutes=2)
_MIN_PING_INTERVAL = timedelta(seconds=2)

_TRANSITIONS: dict[str, frozenset[str]] = {
    "assigned": frozenset({"heading_to_restaurant", "failed"}),
    "heading_to_restaurant": frozenset({"picked_up", "failed"}),
    "picked_up": frozenset({"heading_to_customer", "failed"}),
    "heading_to_customer": frozenset({"delivered", "failed"}),
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _locked_order(session: Session, order_id: uuid.UUID) -> Order:
    order = session.scalar(
        select(Order).where(Order.id == order_id).with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


def _courier_response(courier: Courier) -> CourierResponse:
    return CourierResponse.model_validate(courier)


def _location_response(delivery: Delivery) -> DeliveryLocationResponse | None:
    if (
        delivery.current_latitude is None
        or delivery.current_longitude is None
        or delivery.location_updated_at is None
    ):
        return None
    return DeliveryLocationResponse(
        latitude=delivery.current_latitude,
        longitude=delivery.current_longitude,
        recorded_at=delivery.location_updated_at,
        accuracy_m=delivery.current_accuracy_m,
    )


def _is_stale(delivery: Delivery) -> bool:
    if delivery.location_updated_at is None:
        return True
    return _utcnow() - delivery.location_updated_at > LOCATION_STALE_AFTER


def delivery_response(delivery: Delivery) -> DeliveryResponse:
    return DeliveryResponse(
        id=delivery.id,
        order_id=delivery.order_id,
        status=delivery.status,
        version=delivery.version,
        courier=(
            _courier_response(delivery.courier)
            if delivery.courier is not None
            else None
        ),
        location=_location_response(delivery),
        location_is_stale=_is_stale(delivery),
        assigned_at=delivery.assigned_at,
        picked_up_at=delivery.picked_up_at,
        delivered_at=delivery.delivered_at,
        failed_at=delivery.failed_at,
        failure_reason=delivery.failure_reason,
        created_at=delivery.created_at,
        updated_at=delivery.updated_at,
    )


def _courier_delivery_response(
    delivery: Delivery, order: Order
) -> CourierDeliveryResponse:
    base = delivery_response(delivery)
    return CourierDeliveryResponse(
        **base.model_dump(),
        order_status=order.status,
        store_id=order.store_id,
        branch_id=order.branch_id,
        total=order.total,
        currency=order.currency,
        delivery_address=order.delivery_address,
        customer_note=order.customer_note,
    )


def _append_delivery_event(
    session: Session,
    delivery: Delivery,
    *,
    actor: User | None,
    actor_type: str,
    previous_status: str | None,
    new_status: str,
    reason: str | None = None,
    metadata: dict[str, object] | None = None,
) -> None:
    session.add(
        DeliveryEvent(
            delivery_id=delivery.id,
            actor_user_id=actor.id if actor is not None else None,
            actor_type=actor_type,
            previous_status=previous_status,
            new_status=new_status,
            reason=reason,
            event_metadata=metadata,
        )
    )


def _require_store(
    session: Session, actor: User, store_id: uuid.UUID, key: str
) -> None:
    try:
        require_store_permission(session, actor, store_id, key)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=403, detail="Insufficient permissions."
        ) from exc


def register_courier(
    session: Session,
    actor: User,
    store_id: uuid.UUID,
    payload: CourierCreateRequest,
) -> CourierResponse:
    _require_store(session, actor, store_id, "orders.manage")
    user = session.scalar(
        select(User).where(User.phone_e164 == payload.phone_e164)
    )
    if user is None or user.status != "active" or user.global_role is None:
        raise HTTPException(
            status_code=404,
            detail="No active courier account exists for that phone number.",
        )
    if user.global_role.key != "courier":
        raise HTTPException(
            status_code=409,
            detail="That account does not have the courier role.",
        )
    existing = session.scalar(
        select(Courier).where(
            Courier.store_id == store_id, Courier.user_id == user.id
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=409,
            detail="That courier already works for this restaurant.",
        )
    courier = Courier(
        store_id=store_id,
        user_id=user.id,
        display_name=payload.display_name,
        phone_e164=payload.phone_e164,
        is_active=True,
    )
    session.add(courier)
    session.flush()
    return _courier_response(courier)


def list_store_couriers(
    session: Session, actor: User, store_id: uuid.UUID
) -> list[CourierResponse]:
    _require_store(session, actor, store_id, "orders.read")
    couriers = session.scalars(
        select(Courier)
        .where(Courier.store_id == store_id, Courier.is_active.is_(True))
        .order_by(Courier.display_name, Courier.id)
    )
    return [_courier_response(courier) for courier in couriers]


def _assignable_courier(
    session: Session,
    store_id: uuid.UUID,
    courier_id: uuid.UUID,
    *,
    order_id: uuid.UUID | None = None,
) -> Courier:
    # Locking the courier row serialises concurrent assignments to one courier,
    # complementing the partial unique index on active deliveries.
    courier = session.scalar(
        select(Courier)
        .where(
            Courier.id == courier_id,
            Courier.store_id == store_id,
        )
        .with_for_update()
    )
    if courier is None:
        raise HTTPException(status_code=404, detail="Courier not found.")
    if not courier.is_active:
        raise HTTPException(
            status_code=409, detail="This courier is not active."
        )
    role = session.scalar(
        select(Role).join(User, User.role_id == Role.id).where(
            User.id == courier.user_id
        )
    )
    if role is None or role.key != "courier":
        raise HTTPException(
            status_code=409,
            detail="This account is no longer a courier.",
        )
    active_query = select(Delivery.id).where(
        Delivery.courier_id == courier.id,
        Delivery.status.in_(ACTIVE_DELIVERY_STATUSES),
    )
    if order_id is not None:
        active_query = active_query.where(Delivery.order_id != order_id)
    active = session.scalar(active_query)
    if active is not None:
        raise HTTPException(
            status_code=409,
            detail="This courier already has an active delivery.",
        )
    return courier


def assign_courier(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    payload: DeliveryAssignRequest,
) -> DeliveryResponse:
    courier_id = payload.courier_id
    reason = payload.reason
    order = _locked_order(session, order_id)
    _require_store(session, actor, order.store_id, "orders.manage")
    if order.status not in {"accepted", "preparing", "ready"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "A courier can be assigned only after the restaurant has "
                "accepted the order and before it is delivered."
            ),
        )
    courier = _assignable_courier(
        session, order.store_id, courier_id, order_id=order.id
    )
    delivery = session.scalar(
        select(Delivery)
        .where(Delivery.order_id == order.id)
        .with_for_update()
    )
    if delivery is not None:
        if delivery.status in TERMINAL_DELIVERY_STATUSES:
            raise HTTPException(
                status_code=409,
                detail="This delivery has already ended.",
            )
        if delivery.courier_id == courier.id:
            return delivery_response(delivery)
        if delivery.status in {"picked_up", "heading_to_customer"}:
            raise HTTPException(
                status_code=409,
                detail="The order has left the restaurant and cannot be reassigned.",
            )
        previous = delivery.status
        delivery.courier_id = courier.id
        delivery.status = "assigned"
        delivery.version += 1
        delivery.assigned_at = _utcnow()
        delivery.failure_reason = None
        _append_delivery_event(
            session,
            delivery,
            actor=actor,
            actor_type="store",
            previous_status=previous,
            new_status="assigned",
            reason=reason or "Reassigned by restaurant.",
            metadata={"courier_id": str(courier.id)},
        )
    else:
        delivery = Delivery(
            order_id=order.id,
            courier_id=courier.id,
            status="assigned",
            assigned_at=_utcnow(),
        )
        session.add(delivery)
        session.flush()
        _append_delivery_event(
            session,
            delivery,
            actor=actor,
            actor_type="store",
            previous_status=None,
            new_status="assigned",
            reason=reason or "Courier assigned by restaurant.",
            metadata={"courier_id": str(courier.id)},
        )
    append_order_event(
        session,
        order,
        actor,
        "store",
        "courier_assigned",
        previous_status=order.status,
        new_status=order.status,
        reason=reason or "Courier assigned.",
        event_metadata={
            "delivery_id": str(delivery.id),
            "courier_id": str(courier.id),
        },
    )
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail="Another delivery was assigned at the same time.",
        ) from exc
    session.refresh(delivery)
    return delivery_response(delivery)


def _courier_profile(
    session: Session, user: User, courier_id: uuid.UUID | None = None
) -> Courier | None:
    query = select(Courier).where(
        Courier.user_id == user.id, Courier.is_active.is_(True)
    )
    if courier_id is not None:
        query = query.where(Courier.id == courier_id)
    return session.scalar(query.order_by(Courier.created_at).limit(1))


def _locked_courier_delivery(
    session: Session, user: User, delivery_id: uuid.UUID
) -> tuple[Delivery, Order]:
    delivery = session.scalar(
        select(Delivery).where(Delivery.id == delivery_id).with_for_update()
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    courier = _courier_profile(session, user, delivery.courier_id)
    if courier is None:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    order = _locked_order(session, delivery.order_id)
    return delivery, order


def list_courier_deliveries(
    session: Session, user: User, *, active_only: bool = False
) -> list[CourierDeliveryResponse]:
    couriers = session.scalars(
        select(Courier).where(
            Courier.user_id == user.id, Courier.is_active.is_(True)
        )
    ).all()
    if not couriers:
        raise HTTPException(
            status_code=403, detail="A courier profile is required."
        )
    query = (
        select(Delivery, Order)
        .join(Order, Order.id == Delivery.order_id)
        .where(Delivery.courier_id.in_([courier.id for courier in couriers]))
        .order_by(Delivery.created_at.desc())
    )
    if active_only:
        query = query.where(Delivery.status.in_(ACTIVE_DELIVERY_STATUSES))
    rows = session.execute(query).all()
    return [_courier_delivery_response(delivery, order) for delivery, order in rows]


def request_courier(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    *,
    reason: str | None = None,
) -> DeliveryResponse:
    """Publish an order to the courier pool (store-side dispatch).

    This is what creates the ``awaiting_courier`` state that
    :func:`list_courier_offers` serves. Idempotent: asking twice for the same
    order reuses the open delivery instead of failing or bumping its version.
    """
    order = _locked_order(session, order_id)
    _require_store(session, actor, order.store_id, "orders.manage")
    if order.status not in {"accepted", "preparing", "ready"}:
        raise HTTPException(
            status_code=409,
            detail=(
                "A courier can be requested only after the restaurant has "
                "accepted the order and before it is delivered."
            ),
        )
    delivery = session.scalar(
        select(Delivery)
        .where(Delivery.order_id == order.id)
        .with_for_update()
    )
    if delivery is not None:
        if delivery.status in TERMINAL_DELIVERY_STATUSES:
            raise HTTPException(
                status_code=409,
                detail="This delivery has already ended.",
            )
        if delivery.status == "awaiting_courier" and delivery.courier_id is None:
            return delivery_response(delivery)
        if delivery.courier_id is not None or delivery.status != "awaiting_courier":
            raise HTTPException(
                status_code=409,
                detail="This order already has a courier.",
            )
    previous = delivery.status if delivery is not None else None
    if delivery is None:
        delivery = Delivery(order_id=order.id, status="awaiting_courier")
        session.add(delivery)
        session.flush()
    else:
        delivery.status = "awaiting_courier"
        delivery.version += 1
    _append_delivery_event(
        session,
        delivery,
        actor=actor,
        actor_type="store",
        previous_status=previous,
        new_status="awaiting_courier",
        reason=reason or "The restaurant requested a courier.",
        metadata={"dispatch": True},
    )
    append_order_event(
        session,
        order,
        actor,
        "store",
        "delivery_status_transition",
        previous_status=order.status,
        new_status=order.status,
        reason=reason or "The restaurant requested a courier.",
        event_metadata={"delivery_id": str(delivery.id)},
    )
    session.flush()
    return delivery_response(delivery)


#: `delivery_events.new_status` marker for a courier declining an offer. It is
#: deliberately not a delivery status: the delivery stays `awaiting_courier` so
#: the store can offer it to somebody else.
OFFER_DECLINED_EVENT = "offer_declined"


def _active_courier_profiles(session: Session, user: User) -> list[Courier]:
    return list(
        session.scalars(
            select(Courier).where(
                Courier.user_id == user.id, Courier.is_active.is_(True)
            )
        ).all()
    )


def list_courier_offers(
    session: Session, user: User
) -> list[CourierDeliveryResponse]:
    """Deliveries offered to this courier: unassigned work for their stores.

    A delivery appears while it is ``awaiting_courier`` with no courier, the
    order is still staffed by the restaurant, and this courier has not already
    declined it. Declines are recorded as events, so an offer can be re-offered
    to a different courier without any extra table.
    """
    couriers = _active_courier_profiles(session, user)
    if not couriers:
        raise HTTPException(
            status_code=403, detail="A courier profile is required."
        )
    store_ids = {courier.store_id for courier in couriers}
    declined = select(DeliveryEvent.delivery_id).where(
        DeliveryEvent.actor_user_id == user.id,
        DeliveryEvent.new_status == OFFER_DECLINED_EVENT,
    )
    rows = session.execute(
        select(Delivery, Order)
        .join(Order, Order.id == Delivery.order_id)
        .where(
            Delivery.status == "awaiting_courier",
            Delivery.courier_id.is_(None),
            Order.store_id.in_(store_ids),
            Order.status.in_({"accepted", "preparing", "ready"}),
            ~Delivery.id.in_(declined),
        )
        .order_by(Delivery.created_at.asc())
    ).all()
    return [
        _courier_delivery_response(delivery, order) for delivery, order in rows
    ]


def _locked_offer(
    session: Session, user: User, delivery_id: uuid.UUID
) -> tuple[Delivery, Order, Courier]:
    delivery = session.scalar(
        select(Delivery).where(Delivery.id == delivery_id).with_for_update()
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="Offer not found.")
    order = _locked_order(session, delivery.order_id)
    courier = next(
        (
            profile
            for profile in _active_courier_profiles(session, user)
            if profile.store_id == order.store_id
        ),
        None,
    )
    if courier is None:
        # Same answer as a missing offer: a courier must not learn that an
        # offer exists for a store they do not deliver for.
        raise HTTPException(status_code=404, detail="Offer not found.")
    if delivery.courier_id is not None or delivery.status != "awaiting_courier":
        raise HTTPException(
            status_code=409,
            detail="This offer is no longer available.",
        )
    return delivery, order, courier


def accept_offer(
    session: Session,
    user: User,
    delivery_id: uuid.UUID,
    *,
    reason: str | None = None,
) -> CourierDeliveryResponse:
    """Self-assign an offered delivery.

    The database still enforces one active delivery per courier through
    ``uq_deliveries_active_courier``; this pre-check turns that constraint into
    a readable 409 instead of a raw integrity error.
    """
    delivery, order, courier = _locked_offer(session, user, delivery_id)
    busy = session.scalar(
        select(Delivery.id).where(
            Delivery.courier_id == courier.id,
            Delivery.status.in_(ACTIVE_DELIVERY_STATUSES),
        )
    )
    if busy is not None and busy != delivery.id:
        raise HTTPException(
            status_code=409,
            detail="Finish your active delivery before accepting a new one.",
        )
    delivery.courier_id = courier.id
    delivery.status = "assigned"
    delivery.version += 1
    delivery.assigned_at = _utcnow()
    delivery.failure_reason = None
    _append_delivery_event(
        session,
        delivery,
        actor=user,
        actor_type="courier",
        previous_status="awaiting_courier",
        new_status="assigned",
        reason=reason or "Courier accepted the delivery offer.",
        metadata={"courier_id": str(courier.id), "self_assigned": True},
    )
    append_order_event(
        session,
        order,
        user,
        "courier",
        "courier_assigned",
        previous_status=order.status,
        new_status=order.status,
        reason=reason or "Courier accepted the delivery offer.",
        event_metadata={
            "delivery_id": str(delivery.id),
            "courier_id": str(courier.id),
        },
    )
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail="Another courier accepted this offer first.",
        ) from exc
    session.refresh(delivery)
    return _courier_delivery_response(delivery, order)


def decline_offer(
    session: Session,
    user: User,
    delivery_id: uuid.UUID,
    *,
    reason: str | None = None,
) -> None:
    """Record that this courier declined the offer.

    The delivery stays ``awaiting_courier`` so the store can offer it again; the
    decline only hides it from the declining courier's offer list.
    """
    delivery, _order, _courier = _locked_offer(session, user, delivery_id)
    _append_delivery_event(
        session,
        delivery,
        actor=user,
        actor_type="courier",
        previous_status="awaiting_courier",
        new_status=OFFER_DECLINED_EVENT,
        reason=reason or "Courier declined the delivery offer.",
        metadata={"declined": True},
    )
    session.flush()


def courier_own_delivery(
    session: Session, user: User, delivery_id: uuid.UUID
) -> CourierDeliveryResponse:
    delivery, order = _locked_courier_delivery(session, user, delivery_id)
    return _courier_delivery_response(delivery, order)


def update_delivery_status(
    session: Session,
    user: User,
    delivery_id: uuid.UUID,
    payload: DeliveryStatusUpdateRequest,
) -> CourierDeliveryResponse:
    delivery, order = _locked_courier_delivery(session, user, delivery_id)
    # Idempotency first: if the requested status is already the current one the
    # transition was applied, so a client retrying after a dropped response gets
    # the current state instead of a spurious version conflict. A genuine
    # conflict (another device moved the delivery elsewhere) still hits the
    # version check below.
    if payload.status == delivery.status:
        return _courier_delivery_response(delivery, order)
    if payload.version is not None and payload.version != delivery.version:
        raise HTTPException(
            status_code=409,
            detail=(
                "This delivery changed on another device. Refresh and retry."
            ),
        )
    if payload.status not in _TRANSITIONS.get(delivery.status, frozenset()):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Delivery transition from '{delivery.status}' to "
                f"'{payload.status}' is not allowed."
            ),
        )
    if payload.status == "failed" and not (payload.reason or "").strip():
        raise HTTPException(
            status_code=422,
            detail="A reason is required for a failed delivery.",
        )

    now = _utcnow()
    previous = delivery.status
    delivery.status = payload.status
    delivery.version += 1
    if payload.status == "picked_up":
        if order.status not in {"ready", "out_for_delivery"}:
            raise HTTPException(
                status_code=409,
                detail="The restaurant has not marked this order ready yet.",
            )
        delivery.picked_up_at = now
        if order.status == "ready":
            order_previous = order.status
            order.status = "out_for_delivery"
            append_order_event(
                session,
                order,
                user,
                "courier",
                "status_transition",
                previous_status=order_previous,
                new_status=order.status,
                reason="Courier picked up the order.",
                event_metadata={"delivery_id": str(delivery.id)},
            )
    elif payload.status == "delivered":
        if order.status != "out_for_delivery":
            raise HTTPException(
                status_code=409,
                detail="Only an out-for-delivery order can be completed.",
            )
        delivery.delivered_at = now
        order_previous = order.status
        order.status = "delivered"
        append_order_event(
            session,
            order,
            user,
            "courier",
            "status_transition",
            previous_status=order_previous,
            new_status="delivered",
            reason="Courier completed the delivery.",
            event_metadata={"delivery_id": str(delivery.id)},
        )
        if (
            order.payment_method == "cash_on_delivery"
            and order.payment_status == "unpaid"
        ):
            order.payment_status = "paid"
            append_order_event(
                session,
                order,
                user,
                "courier",
                "payment_status_transition",
                previous_status=order.status,
                new_status=order.status,
                reason="Cash collected on delivery.",
                event_metadata={"payment_status": "paid", "method": "cash"},
            )
    elif payload.status == "failed":
        delivery.failed_at = now
        delivery.failure_reason = (payload.reason or "").strip()[:300]

    _append_delivery_event(
        session,
        delivery,
        actor=user,
        actor_type="courier",
        previous_status=previous,
        new_status=payload.status,
        reason=payload.reason,
        metadata={"order_id": str(order.id)},
    )
    session.flush()
    return _courier_delivery_response(delivery, order)


def record_location(
    session: Session,
    user: User,
    payload: CourierLocationRequest,
) -> DeliveryResponse:
    delivery = session.scalar(
        select(Delivery)
        .where(Delivery.id == payload.delivery_id)
        .with_for_update()
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    courier = _courier_profile(session, user, delivery.courier_id)
    if courier is None:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    if delivery.status not in ACTIVE_DELIVERY_STATUSES:
        raise HTTPException(
            status_code=409,
            detail="Location is accepted only for an active delivery.",
        )
    recorded_at = payload.recorded_at or _utcnow()
    if recorded_at.tzinfo is None:
        raise HTTPException(
            status_code=422, detail="recorded_at must include a timezone."
        )
    recorded_at = recorded_at.astimezone(timezone.utc)
    now = _utcnow()
    if recorded_at > now + _MAX_FUTURE_SKEW:
        raise HTTPException(
            status_code=422, detail="The location timestamp is in the future."
        )
    if recorded_at < now - _MAX_LOCATION_AGE:
        raise HTTPException(
            status_code=422, detail="The location update is stale."
        )
    latest = session.scalar(
        select(CourierLocation)
        .where(CourierLocation.delivery_id == delivery.id)
        .order_by(CourierLocation.recorded_at.desc())
        .limit(1)
    )
    if latest is not None:
        if recorded_at <= latest.recorded_at:
            raise HTTPException(
                status_code=409,
                detail="An older or duplicate location was ignored.",
            )
        if recorded_at - latest.recorded_at < _MIN_PING_INTERVAL:
            raise HTTPException(
                status_code=429,
                detail="Location updates are too frequent.",
            )
    delivery.current_latitude = payload.latitude
    delivery.current_longitude = payload.longitude
    delivery.current_accuracy_m = payload.accuracy_m
    delivery.location_updated_at = recorded_at
    session.add(
        CourierLocation(
            delivery_id=delivery.id,
            courier_id=courier.id,
            latitude=payload.latitude,
            longitude=payload.longitude,
            accuracy_m=payload.accuracy_m,
            recorded_at=recorded_at,
        )
    )
    session.flush()
    return delivery_response(delivery)


def _store_can_read(session: Session, user: User, store_id: uuid.UUID) -> bool:
    if user.global_role is not None and user.global_role.key == "admin":
        return True
    try:
        require_store_permission(session, user, store_id, "orders.read")
        return True
    except AuthorizationDenied:
        return False


def tracking(
    session: Session, user: User, order_id: uuid.UUID
) -> TrackingResponse:
    order = session.scalar(select(Order).where(Order.id == order_id))
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    delivery = session.scalar(
        select(Delivery).where(Delivery.order_id == order.id)
    )

    allowed = False
    if user.global_role is not None and user.global_role.key == "customer":
        allowed = order.customer_id == user.id
    if not allowed and _store_can_read(session, user, order.store_id):
        allowed = True
    if not allowed and delivery is not None:
        allowed = (
            _courier_profile(session, user, delivery.courier_id) is not None
        )
    if not allowed:
        # Do not reveal whether another customer's order exists.
        raise HTTPException(status_code=404, detail="Order not found.")

    location = None
    if delivery is not None and delivery.status in ACTIVE_DELIVERY_STATUSES:
        location = _location_response(delivery)
    return TrackingResponse(
        order_id=order.id,
        order_status=order.status,
        delivery_status=delivery.status if delivery is not None else None,
        courier=(
            TrackingCourierResponse(
                display_name=delivery.courier.display_name,
                phone_e164=delivery.courier.phone_e164,
            )
            if delivery is not None and delivery.courier is not None
            else None
        ),
        location=location,
        location_is_stale=(
            _is_stale(delivery) if delivery is not None else True
        ),
        updated_at=delivery.updated_at if delivery is not None else None,
    )


#: Marker stored in `delivery_events.event_metadata["kind"]` for a proof record.
PROOF_EVENT_KIND = "delivery_proof"
_PROOF_MAX_BYTES = 5 * 1024 * 1024
_PROOF_MEDIA_SUFFIX = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def _proof_directory() -> Path:
    """Private directory holding delivery proof files.

    Deliberately outside the static/asset tree: nothing in it is served without
    an authenticated request. ``SOFRA_DELIVERY_PROOF_DIR`` lets a deployment
    point this at a mounted private volume.
    """
    configured = os.getenv("SOFRA_DELIVERY_PROOF_DIR")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[2] / "var" / "delivery_proofs"


def _decode_proof_payload(value: str, label: str) -> bytes:
    try:
        raw = base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=422, detail=f"{label} is not valid base64."
        ) from exc
    if not raw:
        raise HTTPException(status_code=422, detail=f"{label} is empty.")
    if len(raw) > _PROOF_MAX_BYTES:
        raise HTTPException(
            status_code=413, detail=f"{label} is larger than 5 MB."
        )
    return raw


def _store_proof_file(
    delivery_id: uuid.UUID, digest: str, raw: bytes, media_type: str
) -> None:
    directory = _proof_directory() / str(delivery_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{digest}{_PROOF_MEDIA_SUFFIX[media_type]}"
    if path.exists():
        return
    path.write_bytes(raw)
    try:
        # Owner-only: the file must never be world-readable.
        os.chmod(path, 0o600)
    except OSError:  # pragma: no cover - Windows ACLs
        pass


def record_proof(
    session: Session,
    user: User,
    delivery_id: uuid.UUID,
    payload: DeliveryProofRequest,
) -> DeliveryProofResponse:
    """Record proof of delivery for one of the courier's own deliveries.

    Stores the photo/signature as content-addressed private files and keeps the
    metadata (hash, size, position, courier, time) in the delivery event log, so
    no schema change is needed and nothing is served from a public path.
    """
    delivery, _order = _locked_courier_delivery(session, user, delivery_id)
    if delivery.status not in {"heading_to_customer", "delivered"}:
        raise HTTPException(
            status_code=409,
            detail="Proof of delivery is accepted only after pickup.",
        )
    photo_sha: str | None = None
    signature_sha: str | None = None
    if payload.photo_base64 is not None:
        raw = _decode_proof_payload(payload.photo_base64, "The photo")
        photo_sha = hashlib.sha256(raw).hexdigest()
        _store_proof_file(
            delivery.id, photo_sha, raw, payload.photo_media_type or "image/jpeg"
        )
    if payload.signature_base64 is not None:
        raw = _decode_proof_payload(payload.signature_base64, "The signature")
        signature_sha = hashlib.sha256(raw).hexdigest()
        _store_proof_file(delivery.id, signature_sha, raw, "image/png")
    captured_at = _utcnow()
    _append_delivery_event(
        session,
        delivery,
        actor=user,
        actor_type="courier",
        previous_status=delivery.status,
        new_status=delivery.status,
        reason="Proof of delivery recorded.",
        metadata={
            "kind": PROOF_EVENT_KIND,
            "proof": {
                "recipient_name": payload.recipient_name,
                "note": payload.note,
                "photo_sha256": photo_sha,
                "signature_sha256": signature_sha,
                "latitude": payload.latitude,
                "longitude": payload.longitude,
                "courier_id": str(delivery.courier_id),
                "captured_at": captured_at.isoformat(),
            },
        },
    )
    session.flush()
    return DeliveryProofResponse(
        delivery_id=delivery.id,
        courier_id=delivery.courier_id,
        recipient_name=payload.recipient_name,
        note=payload.note,
        has_photo=photo_sha is not None,
        photo_sha256=photo_sha,
        signature_sha256=signature_sha,
        latitude=payload.latitude,
        longitude=payload.longitude,
        captured_at=captured_at,
    )


def delivery_proof(
    session: Session, user: User, delivery_id: uuid.UUID
) -> DeliveryProofResponse:
    delivery = session.scalar(
        select(Delivery).where(Delivery.id == delivery_id)
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    order = session.scalar(select(Order).where(Order.id == delivery.order_id))
    allowed = _courier_profile(session, user, delivery.courier_id) is not None
    if not allowed and order is not None:
        if user.global_role is not None and user.global_role.key == "customer":
            allowed = order.customer_id == user.id
        if not allowed:
            allowed = _store_can_read(session, user, order.store_id)
    if not allowed:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    event = session.scalar(
        select(DeliveryEvent)
        .where(
            DeliveryEvent.delivery_id == delivery.id,
            DeliveryEvent.event_metadata["kind"].astext == PROOF_EVENT_KIND,
        )
        .order_by(DeliveryEvent.created_at.desc())
        .limit(1)
    )
    if event is None or not event.event_metadata:
        raise HTTPException(
            status_code=404, detail="No proof of delivery was recorded."
        )
    proof = event.event_metadata.get("proof", {})
    return DeliveryProofResponse(
        delivery_id=delivery.id,
        courier_id=delivery.courier_id,
        recipient_name=proof.get("recipient_name"),
        note=proof.get("note"),
        has_photo=proof.get("photo_sha256") is not None,
        photo_sha256=proof.get("photo_sha256"),
        signature_sha256=proof.get("signature_sha256"),
        latitude=proof.get("latitude"),
        longitude=proof.get("longitude"),
        captured_at=event.created_at,
    )
