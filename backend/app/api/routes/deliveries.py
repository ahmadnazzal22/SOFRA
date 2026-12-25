"""Courier, delivery assignment and customer tracking routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.identity import User
from app.schemas.ordering import (
    CourierCreateRequest,
    CourierDeliveryResponse,
    CourierLocationRequest,
    CourierResponse,
    DeliveryAssignRequest,
    DeliveryProofRequest,
    DeliveryProofResponse,
    DeliveryReasonRequest,
    DeliveryResponse,
    DeliveryStatusUpdateRequest,
    TrackingResponse,
)
from app.services.deliveries import (
    accept_offer,
    assign_courier,
    courier_own_delivery,
    decline_offer,
    delivery_proof,
    list_courier_deliveries,
    list_courier_offers,
    list_store_couriers,
    record_location,
    record_proof,
    register_courier,
    request_courier,
    tracking,
    update_delivery_status,
)

router = APIRouter(tags=["deliveries"])


@router.get(
    "/stores/{store_id}/couriers", response_model=list[CourierResponse]
)
def get_store_couriers(
    store_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[CourierResponse]:
    return list_store_couriers(session, user, store_id)


@router.post(
    "/stores/{store_id}/couriers",
    response_model=CourierResponse,
    status_code=201,
)
def post_store_courier(
    store_id: uuid.UUID,
    body: CourierCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CourierResponse:
    return register_courier(session, user, store_id, body)


@router.post(
    "/orders/{order_id}/delivery/assign", response_model=DeliveryResponse
)
def post_assign_courier(
    order_id: uuid.UUID,
    body: DeliveryAssignRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryResponse:
    return assign_courier(session, user, order_id, body)


@router.post(
    "/orders/{order_id}/delivery/request", response_model=DeliveryResponse
)
def post_request_courier(
    order_id: uuid.UUID,
    body: DeliveryReasonRequest | None = None,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryResponse:
    """Publish an accepted order to the courier pool (store dispatch)."""
    return request_courier(
        session, user, order_id, reason=body.reason if body else None
    )


@router.get("/orders/{order_id}/tracking", response_model=TrackingResponse)
def get_order_tracking(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> TrackingResponse:
    return tracking(session, user, order_id)


@router.get(
    "/courier/offers", response_model=list[CourierDeliveryResponse]
)
def get_courier_offers(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[CourierDeliveryResponse]:
    """Unassigned deliveries offered to the calling courier's stores."""
    return list_courier_offers(session, user)


@router.post(
    "/courier/offers/{delivery_id}/accept",
    response_model=CourierDeliveryResponse,
)
def post_accept_offer(
    delivery_id: uuid.UUID,
    body: DeliveryReasonRequest | None = None,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CourierDeliveryResponse:
    return accept_offer(
        session, user, delivery_id, reason=body.reason if body else None
    )


@router.post("/courier/offers/{delivery_id}/decline", status_code=204)
def post_decline_offer(
    delivery_id: uuid.UUID,
    body: DeliveryReasonRequest | None = None,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> None:
    decline_offer(
        session, user, delivery_id, reason=body.reason if body else None
    )


@router.get(
    "/courier/deliveries", response_model=list[CourierDeliveryResponse]
)
def get_courier_deliveries(
    active_only: bool = Query(default=False),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[CourierDeliveryResponse]:
    return list_courier_deliveries(session, user, active_only=active_only)


@router.get(
    "/courier/deliveries/{delivery_id}",
    response_model=CourierDeliveryResponse,
)
def get_courier_delivery(
    delivery_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CourierDeliveryResponse:
    return courier_own_delivery(session, user, delivery_id)


@router.patch(
    "/courier/deliveries/{delivery_id}/status",
    response_model=CourierDeliveryResponse,
)
def patch_courier_delivery_status(
    delivery_id: uuid.UUID,
    body: DeliveryStatusUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CourierDeliveryResponse:
    return update_delivery_status(session, user, delivery_id, body)


@router.post(
    "/courier/deliveries/{delivery_id}/proof",
    response_model=DeliveryProofResponse,
    status_code=201,
)
def post_delivery_proof(
    delivery_id: uuid.UUID,
    body: DeliveryProofRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryProofResponse:
    """Record proof of delivery: recipient, note, photo/signature, position."""
    return record_proof(session, user, delivery_id, body)


@router.get(
    "/courier/deliveries/{delivery_id}/proof",
    response_model=DeliveryProofResponse,
)
def get_delivery_proof(
    delivery_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryProofResponse:
    return delivery_proof(session, user, delivery_id)


@router.post(
    "/courier/location", response_model=DeliveryResponse, status_code=201
)
def post_courier_location(
    body: CourierLocationRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryResponse:
    return record_location(session, user, body)
