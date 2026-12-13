"""Courier-facing offers, availability, COD collection and wallet routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_current_user, get_db
from app.models.identity import User
from app.schemas.courier_ops import (
    AvailabilityResponse,
    AvailabilityUpdateRequest,
    CashSettlementCreateRequest,
    CashSettlementDecisionRequest,
    CashSettlementResponse,
    CodCollectionRequest,
    CodCollectionResponse,
    CodDestinationCreateRequest,
    CodDestinationResponse,
    CourierOfferRejectResponse,
    CourierOfferResponse,
    WalletResponse,
)
from app.schemas.delivery_tracking import DeliveryTrackingResponse
from app.services import courier_ops
from app.services import delivery_tracking as tracking
from app.services.rate_limit import enforce_courier_list_limits

router = APIRouter(tags=["courier operations"])


@router.get("/courier/availability", response_model=AvailabilityResponse)
def get_availability(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> AvailabilityResponse:
    return AvailabilityResponse.model_validate(
        courier_ops.availability_snapshot(session, user)
    )


@router.put("/courier/availability", response_model=AvailabilityResponse)
def put_availability(
    body: AvailabilityUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> AvailabilityResponse:
    """Idempotent online/offline switch.

    Going offline never cancels or changes an accepted or picked-up task; it
    only stops new offers from being issued.
    """
    return AvailabilityResponse.model_validate(
        courier_ops.set_availability(session, user, body.status)
    )


@router.get("/courier/offers", response_model=list[CourierOfferResponse])
def get_offers(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=50),
) -> list[CourierOfferResponse]:
    enforce_courier_list_limits(session, user.id)
    try:
        tracking.sweep_expired_offer_redistributions(session)
    except Exception:
        # best-effort; do not block listing
        session.rollback()
    rows = courier_ops.list_offers(session, user, limit)
    return [CourierOfferResponse.model_validate(row) for row in rows]


@router.post(
    "/courier/offers/{offer_id}/accept",
    response_model=DeliveryTrackingResponse,
)
def post_accept_offer(
    offer_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryTrackingResponse:
    return tracking.accept_offer(session, user, offer_id)


@router.post(
    "/courier/offers/{offer_id}/reject",
    response_model=CourierOfferRejectResponse,
)
def post_reject_offer(
    offer_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CourierOfferRejectResponse:
    return CourierOfferRejectResponse.model_validate(
        tracking.reject_offer(session, user, offer_id)
    )


@router.get("/courier/cod/due")
def get_due_cod(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[dict]:
    return courier_ops.list_due_cod(session, user, limit)


@router.post(
    "/courier/cod/collections",
    response_model=CodCollectionResponse,
    status_code=201,
)
def post_cod_collection(
    body: CodCollectionRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CodCollectionResponse:
    return CodCollectionResponse.model_validate(
        courier_ops.record_cod_collection(
            session,
            user,
            order_id=body.order_id,
            amount=body.amount,
            collected_at=body.collected_at,
        )
    )


@router.get(
    "/courier/cod/destinations",
    response_model=list[CodDestinationResponse],
)
def get_destinations(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[CodDestinationResponse]:
    """Admin-only version history of approved COD transfer destinations."""
    return [
        CodDestinationResponse.model_validate(row)
        for row in courier_ops.list_destinations(session, admin)
    ]


@router.post(
    "/courier/cod/destinations",
    response_model=CodDestinationResponse,
    status_code=201,
)
def post_destination(
    body: CodDestinationCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> CodDestinationResponse:
    """Register an operator-supplied destination as a new retired version."""
    return CodDestinationResponse.model_validate(
        courier_ops.register_destination(
            session,
            admin,
            label=body.label,
            destination_ref=body.destination_ref,
            metadata=body.metadata,
        )
    )


@router.post(
    "/courier/cod/destinations/{destination_id}/activate",
    response_model=CodDestinationResponse,
)
def post_activate_destination(
    destination_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> CodDestinationResponse:
    """Activate exactly one destination version; older versions are retired."""
    return CodDestinationResponse.model_validate(
        courier_ops.activate_destination(session, admin, destination_id)
    )


@router.get("/courier/wallet", response_model=WalletResponse)
def get_wallet(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    limit: int = Query(default=100, ge=1, le=200),
) -> WalletResponse:
    return WalletResponse.model_validate(
        courier_ops.wallet_snapshot(session, user, limit=limit)
    )


@router.get(
    "/courier/settlements",
    response_model=list[CashSettlementResponse],
)
def get_settlements(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[CashSettlementResponse]:
    return [
        CashSettlementResponse.model_validate(row)
        for row in courier_ops.list_settlements(session, user)
    ]


@router.post(
    "/courier/settlements",
    response_model=CashSettlementResponse,
    status_code=201,
)
def post_settlement(
    body: CashSettlementCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CashSettlementResponse:
    """Declare a cash transfer. This does not release the wallet block."""
    return CashSettlementResponse.model_validate(
        courier_ops.create_settlement(
            session,
            user,
            amount=body.amount,
            transfer_reference=body.transfer_reference,
            note=body.note,
            idempotency_key=body.idempotency_key,
        )
    )


@router.post(
    "/courier/settlements/{settlement_id}/confirm",
    response_model=CashSettlementResponse,
)
def post_confirm_settlement(
    settlement_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> CashSettlementResponse:
    return CashSettlementResponse.model_validate(
        courier_ops.confirm_settlement(session, admin, settlement_id)
    )


@router.post(
    "/courier/settlements/{settlement_id}/reject",
    response_model=CashSettlementResponse,
)
def post_reject_settlement(
    settlement_id: uuid.UUID,
    body: CashSettlementDecisionRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> CashSettlementResponse:
    return CashSettlementResponse.model_validate(
        courier_ops.reject_settlement(session, admin, settlement_id, body.reason)
    )
