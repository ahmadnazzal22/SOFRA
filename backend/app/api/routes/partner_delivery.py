"""Partner-dashboard delivery compatibility routes.

The restored restaurant dashboard (integration branch) was written against
``/stores/{id}/couriers``, ``/orders/{id}/delivery/assign|request`` and
``/orders/{id}/tracking``. The main backend evolved its own delivery system
(``delivery_tracking`` service + courier offers), so these thin routes map
the dashboard's contract onto the existing services — same authorization
(store membership / orders.manage), same state machine, no parallel logic.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.courier import CourierProfile
from app.models.delivery import OrderDelivery, OrderLocationPing
from app.models.identity import Role, User
from app.models.orders import Order
from app.services import delivery_tracking as tracking
from app.services.authorization import AuthorizationDenied
from app.services.partner_access import is_admin, require_partner_store

router = APIRouter(tags=["partner delivery compat"])

_LOCATION_STALE_AFTER = timedelta(seconds=120)


class _CourierOut(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    user_id: uuid.UUID
    display_name: str
    phone_e164: str
    is_active: bool
    created_at: datetime


class _AssignIn(BaseModel):
    courier_id: uuid.UUID


class _RequestIn(BaseModel):
    reason: str | None = None


class _TrackingCourier(BaseModel):
    display_name: str
    phone_e164: str | None


class _TrackingLocation(BaseModel):
    latitude: str
    longitude: str
    recorded_at: str
    accuracy_m: str | None


class _TrackingOut(BaseModel):
    order_id: uuid.UUID
    order_status: str
    delivery_status: str | None
    courier: _TrackingCourier | None
    location: _TrackingLocation | None
    location_is_stale: bool
    updated_at: str | None


def _partner_store_or_404(session: Session, user: User, store_id: uuid.UUID) -> None:
    try:
        require_partner_store(session, user, store_id)
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=404, detail="Store not found.") from exc


@router.get("/stores/{store_id}/couriers", response_model=list[_CourierOut])
def list_store_couriers_compat(
    store_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[_CourierOut]:
    _partner_store_or_404(session, user, store_id)
    rows = session.execute(
        select(CourierProfile, User)
        .join(User, User.id == CourierProfile.user_id)
        .join(Role, Role.id == User.role_id)
        .where(Role.key == "courier", User.status == "active")
        .order_by(User.full_name)
    ).all()
    out: list[_CourierOut] = []
    for profile, courier_user in rows:
        out.append(
            _CourierOut(
                id=courier_user.id,
                store_id=store_id,
                user_id=courier_user.id,
                display_name=courier_user.full_name or courier_user.username or "Courier",
                phone_e164=courier_user.phone_e164 or "",
                is_active=True,
                created_at=courier_user.created_at or profile.updated_at or datetime.now(UTC),
            )
        )
    return out


@router.post("/orders/{order_id}/delivery/assign")
def assign_courier_compat(
    order_id: uuid.UUID,
    body: _AssignIn,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    return tracking.assign_courier(session, user, order_id, body.courier_id)


@router.post("/orders/{order_id}/delivery/request")
def request_courier_compat(
    order_id: uuid.UUID,
    body: _RequestIn | None = None,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
):
    return tracking.dispatch_courier(session, user, order_id)


@router.get("/orders/{order_id}/tracking", response_model=_TrackingOut)
def get_order_tracking_compat(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> _TrackingOut:
    order = session.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    delivery = session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    allowed = (
        is_admin(user)
        or order.customer_id == user.id
        or (delivery is not None and delivery.courier_id == user.id)
    )
    if not allowed:
        try:
            require_partner_store(session, user, order.store_id)
            allowed = True
        except AuthorizationDenied:
            allowed = False
    if not allowed:
        raise HTTPException(status_code=404, detail="Order not found.")

    courier_out: _TrackingCourier | None = None
    if delivery is not None and delivery.courier_id is not None:
        courier_user = session.get(User, delivery.courier_id)
        if courier_user is not None:
            profile = session.scalar(
                select(CourierProfile).where(CourierProfile.user_id == courier_user.id)
            )
            courier_out = _TrackingCourier(
                display_name=courier_user.full_name
                or courier_user.username
                or "Courier",
                phone_e164=courier_user.phone_e164,
            )

    location_out: _TrackingLocation | None = None
    updated_at: datetime | None = (
        getattr(delivery, "updated_at", None) or delivery.assigned_at
        if delivery
        else None
    )
    if delivery is not None:
        ping = session.scalars(
            select(OrderLocationPing)
            .where(OrderLocationPing.order_id == order.id)
            .order_by(OrderLocationPing.recorded_at.desc())
            .limit(1)
        ).first()
        if ping is not None:
            location_out = _TrackingLocation(
                latitude=str(ping.latitude),
                longitude=str(ping.longitude),
                recorded_at=ping.recorded_at.isoformat(),
                accuracy_m=str(ping.accuracy_m) if ping.accuracy_m is not None else None,
            )
            updated_at = ping.recorded_at

    stale = False
    if location_out is not None and updated_at is not None:
        age = datetime.now(UTC) - updated_at
        stale = age > _LOCATION_STALE_AFTER

    return _TrackingOut(
        order_id=order.id,
        order_status=order.status,
        delivery_status=delivery.state if delivery else None,
        courier=courier_out,
        location=location_out,
        location_is_stale=stale,
        updated_at=updated_at.isoformat() if updated_at else None,
    )
