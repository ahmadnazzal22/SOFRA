from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_delivery_tracking
from app.models.identity import User
from app.schemas.delivery_tracking import (
    CourierAssignmentRequest,
    CourierLocationRequest,
    DeliveryCompletionRequest,
    DeliveryTrackingResponse,
)
from app.services import delivery_tracking as tracking
from app.services import proof_storage as proof_store
from app.models.orders import Order
from app.models.delivery import OrderDelivery
from sqlalchemy import select
from fastapi import HTTPException, Response
from app.models.stores import StoreMembership
from app.services.rate_limit import (
    enforce_courier_list_limits,
    enforce_delivery_read_limits,
)

router = APIRouter(
    tags=["delivery tracking"],
    dependencies=[Depends(require_delivery_tracking)],
)


@router.post(
    "/orders/{order_id}/courier-assignment",
    response_model=DeliveryTrackingResponse,
    status_code=201,
)
def post_courier_assignment(
    order_id: uuid.UUID,
    body: CourierAssignmentRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryTrackingResponse:
    return tracking.assign_courier(session, user, order_id, body.courier_id)


@router.post(
    "/orders/{order_id}/courier-dispatch",
    response_model=DeliveryTrackingResponse,
    status_code=201,
)
def post_courier_dispatch(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryTrackingResponse:
    return tracking.dispatch_courier(session, user, order_id)


@router.post(
    "/orders/{order_id}/delivery/accept",
    response_model=DeliveryTrackingResponse,
)
def post_delivery_accept(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryTrackingResponse:
    return tracking.accept_delivery(session, user, order_id)


@router.post(
    "/orders/{order_id}/delivery/pickup",
    response_model=DeliveryTrackingResponse,
)
def post_delivery_pickup(
    order_id: uuid.UUID,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryTrackingResponse:
    return tracking.pickup_order(
        session, user, order_id, idempotency_key=idempotency_key
    )


@router.post(
    "/orders/{order_id}/delivery/location",
    response_model=DeliveryTrackingResponse,
)
def post_delivery_location(
    order_id: uuid.UUID,
    body: CourierLocationRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryTrackingResponse:
    return tracking.record_location(session, user, order_id, body)


@router.post(
    "/orders/{order_id}/delivery/complete",
    response_model=DeliveryTrackingResponse,
)
def post_delivery_complete(
    order_id: uuid.UUID,
    body: DeliveryCompletionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryTrackingResponse:
    return tracking.complete_delivery(
        session,
        user,
        order_id,
        body.reason,
        idempotency_key=idempotency_key,
        location_exception_id=body.location_exception_id,
        proof_type=body.proof_type,
        proof_reference=body.proof_reference,
    )


@router.get(
    "/courier/deliveries",
    response_model=list[DeliveryTrackingResponse],
)
def get_courier_deliveries(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=50),
) -> list[DeliveryTrackingResponse]:
    enforce_courier_list_limits(session, user.id)
    return tracking.list_courier_deliveries(session, user, limit)


@router.get(
    "/orders/{order_id}/delivery",
    response_model=DeliveryTrackingResponse,
)
def get_order_delivery(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    history: int = Query(default=20, ge=1, le=100),
) -> DeliveryTrackingResponse:
    enforce_delivery_read_limits(session, user.id)
    return tracking.get_delivery(session, user, order_id, history)


from pydantic import BaseModel as _BM

class _ProofUpload(_BM):
    proof_type: str = "photo"
    mime_type: str = "application/octet-stream"
    data_base64: str

@router.post("/orders/{order_id}/delivery/proof", status_code=201)
def upload_delivery_proof(
    order_id: uuid.UUID,
    body: _ProofUpload,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict:
    """Store proof-of-delivery bytes and return an opaque proof_id."""
    import base64
    order = session.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    delivery = session.scalar(select(OrderDelivery).where(OrderDelivery.order_id == order_id))
    if delivery is None or delivery.courier_id != user.id:
        raise HTTPException(status_code=403, detail="Not the assigned courier.")
    ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp", "image/gif"}
    if body.mime_type not in ALLOWED_MIME:
        raise HTTPException(status_code=422, detail="Unsupported mime type.")
    try:
        data = base64.b64decode(body.data_base64, validate=True)
    except Exception:
        raise HTTPException(status_code=422, detail="Invalid base64 data.")
    if len(data) == 0 or len(data) > 5 * 1024 * 1024:
        raise HTTPException(status_code=422, detail="Proof size must be between 1 byte and 5 MiB.")
    try:
        proof_store.validate_proof_bytes(body.mime_type, data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    proof_id = proof_store.store_proof(
        order_id=str(order_id), courier_id=str(user.id), proof_type=body.proof_type,
        data=data, mime_type=body.mime_type,
    )
    return {"proof_id": proof_id, "proof_reference": proof_id}


@router.get("/proofs/{proof_id}")
def get_delivery_proof(
    proof_id: str,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> Response:
    """Retrieve proof bytes. RBAC: courier owner, store member, or admin."""
    result = proof_store.get_proof(proof_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Proof not found.")
    data, meta = result
    is_admin = getattr(user, "global_role", None) is not None and getattr(user.global_role, "name", None) == "admin"
    allowed = is_admin or str(user.id) == meta.get("courier_id")
    if not allowed:
        order = session.get(Order, uuid.UUID(meta["order_id"]))
        if order is not None:
            membership = session.scalar(select(StoreMembership).where(
                StoreMembership.user_id == user.id,
                StoreMembership.store_id == order.store_id,
                StoreMembership.status == "active",
            ))
            allowed = membership is not None
    if not allowed:
        raise HTTPException(status_code=403, detail="Not authorized to view this proof.")
    return Response(content=data, media_type=meta.get("mime_type", "application/octet-stream"))
