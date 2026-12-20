from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_current_user
from app.db.session import get_db
from app.models.identity import User
from app.schemas.delivery_pricing import (
    DeliveryPricingPolicyCreateRequest,
    DeliveryPricingPolicyResponse,
    DeliveryPricingPolicyStatusRequest,
    DeliveryPricingPolicyUpdateRequest,
    DeliveryQuoteRequest,
    DeliveryQuoteResponse,
    DeliveryZoneCreateRequest,
    DeliveryZoneResponse,
    FuelPriceCreateRequest,
    FuelPriceResponse,
)
from app.services import delivery_pricing_service

router = APIRouter(tags=["delivery pricing"])
admin_router = APIRouter(prefix="/admin", tags=["delivery pricing administration"])


@router.post("/delivery/quote", response_model=DeliveryQuoteResponse)
def quote_delivery(
    body: DeliveryQuoteRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryQuoteResponse:
    result = delivery_pricing_service.quote(
        session,
        branch_id=body.branch_id,
        latitude=body.latitude,
        longitude=body.longitude,
        subtotal=body.subtotal,
        customer_id=user.id,
    )
    return delivery_pricing_service.quote_response(result)


@router.post(
    "/branches/{branch_id}/delivery-pricing/preview",
    response_model=DeliveryQuoteResponse,
)
def preview_branch_pricing(
    branch_id: uuid.UUID,
    body: DeliveryQuoteRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryQuoteResponse:
    return delivery_pricing_service.pricing_preview(
        session, user, branch_id, body.latitude, body.longitude, body.subtotal
    )


@router.get(
    "/stores/{store_id}/delivery-policies",
    response_model=list[DeliveryPricingPolicyResponse],
)
def list_policies(
    store_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[DeliveryPricingPolicyResponse]:
    return delivery_pricing_service.list_policies(session, user, store_id)


@router.post(
    "/stores/{store_id}/delivery-policies",
    response_model=DeliveryPricingPolicyResponse,
    status_code=201,
)
def create_policy(
    store_id: uuid.UUID,
    body: DeliveryPricingPolicyCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryPricingPolicyResponse:
    return delivery_pricing_service.create_policy(session, user, store_id, body)


@router.patch(
    "/delivery-policies/{policy_id}",
    response_model=DeliveryPricingPolicyResponse,
)
def update_policy(
    policy_id: uuid.UUID,
    body: DeliveryPricingPolicyUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryPricingPolicyResponse:
    return delivery_pricing_service.update_policy(session, user, policy_id, body)


@router.post(
    "/delivery-policies/{policy_id}/status",
    response_model=DeliveryPricingPolicyResponse,
)
def set_policy_status(
    policy_id: uuid.UUID,
    body: DeliveryPricingPolicyStatusRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryPricingPolicyResponse:
    return delivery_pricing_service.set_policy_status(session, user, policy_id, body)


@router.get(
    "/branches/{branch_id}/delivery-zones",
    response_model=list[DeliveryZoneResponse],
)
def list_zones(
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[DeliveryZoneResponse]:
    return delivery_pricing_service.list_zones(session, user, branch_id)


@router.post(
    "/branches/{branch_id}/delivery-zones",
    response_model=DeliveryZoneResponse,
    status_code=201,
)
def create_zone(
    branch_id: uuid.UUID,
    body: DeliveryZoneCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryZoneResponse:
    return delivery_pricing_service.create_zone(session, user, branch_id, body)


@router.post(
    "/delivery-zones/{zone_id}/status",
    response_model=DeliveryZoneResponse,
)
def set_zone_status(
    zone_id: uuid.UUID,
    active: bool = Query(...),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryZoneResponse:
    return delivery_pricing_service.set_zone_active(session, user, zone_id, active)


@admin_router.get("/delivery/fuel-prices", response_model=list[FuelPriceResponse])
def list_fuel_prices(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[FuelPriceResponse]:
    del admin
    return delivery_pricing_service.list_fuel_prices(session, limit)


@admin_router.post(
    "/delivery/fuel-prices", response_model=FuelPriceResponse, status_code=201
)
def record_fuel_price(
    body: FuelPriceCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> FuelPriceResponse:
    return delivery_pricing_service.record_fuel_price(session, admin, body)
