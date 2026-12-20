from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db, require_test_environment
from app.models.identity import User
from app.models.orders import Order
from app.schemas.orders import (
    CancellationDecisionRequest,
    CancellationRequestBody,
    OrderCreateRequest,
    OrderQuoteResponse,
    OrderResponse,
    OrderStatusUpdateRequest,
)
from app.services.orders import (
    cancel_or_request_cancellation,
    create_order,
    decide_cancellation_request,
    get_customer_order,
    get_store_order,
    list_customer_orders,
    list_store_orders,
    quote_order,
    request_store_cancellation,
    update_order_status,
)
from app.services.rate_limit import enforce_delivery_read_limits

router = APIRouter(
    tags=["orders"],
    dependencies=[Depends(require_test_environment)],
)


@router.post("/orders/quote", response_model=OrderQuoteResponse)
def post_order_quote(
    body: OrderCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OrderQuoteResponse:
    return quote_order(session, user, body)


@router.post("/orders", response_model=OrderResponse, status_code=201)
def post_order(
    body: OrderCreateRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", max_length=128),
    expected_total: Decimal | None = Header(
        default=None,
        alias="X-Expected-Order-Total",
        gt=0,
    ),
    quote_fingerprint: str | None = Header(
        default=None,
        alias="X-Quote-Fingerprint",
        min_length=16,
        max_length=128,
    ),
    quote_expires_at: datetime | None = Header(
        default=None,
        alias="X-Quote-Expires-At",
    ),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OrderResponse:
    return create_order(
        session,
        user,
        body,
        idempotency_key,
        expected_total,
        quote_fingerprint=quote_fingerprint,
        quote_expires_at=quote_expires_at,
    )


@router.get("/orders", response_model=list[OrderResponse])
def get_my_orders(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[OrderResponse]:
    return list_customer_orders(session, user, offset, limit)


@router.get("/orders/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OrderResponse:
    # The customer's tracking loop reads this endpoint next to
    # /orders/{id}/delivery, so it shares that read ceiling: without it the loop
    # would be half-unlimited.
    enforce_delivery_read_limits(session, user.id)
    owned = session.scalar(
        select(Order.id).where(
            Order.id == order_id,
            Order.customer_id == user.id,
        )
    )
    if owned is not None:
        return get_customer_order(session, user, order_id)
    try:
        return get_store_order(session, user, order_id)
    except HTTPException as exc:
        if exc.status_code == 403:
            raise HTTPException(status_code=404, detail="Order not found.") from exc
        raise


@router.get("/stores/{store_id}/orders", response_model=list[OrderResponse])
def get_store_orders(
    store_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[OrderResponse]:
    return list_store_orders(session, user, store_id, offset, limit)


@router.patch("/orders/{order_id}/status", response_model=OrderResponse)
def patch_order_status(
    order_id: uuid.UUID,
    body: OrderStatusUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OrderResponse:
    return update_order_status(session, user, order_id, body.status, body.reason)


@router.post("/orders/{order_id}/cancel", response_model=OrderResponse)
def post_cancel_order(
    order_id: uuid.UUID,
    body: CancellationRequestBody,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OrderResponse:
    return cancel_or_request_cancellation(session, user, order_id, body.reason)


@router.post(
    "/orders/{order_id}/store-cancellation-request",
    response_model=OrderResponse,
)
def post_store_cancellation_request(
    order_id: uuid.UUID,
    body: CancellationRequestBody,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OrderResponse:
    if body.reason is None:
        raise HTTPException(
            status_code=422, detail="A cancellation reason is required."
        )
    return request_store_cancellation(session, user, order_id, body.reason)


@router.post(
    "/orders/{order_id}/cancellation-decision",
    response_model=OrderResponse,
)
def post_cancellation_decision(
    order_id: uuid.UUID,
    body: CancellationDecisionRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OrderResponse:
    return decide_cancellation_request(
        session,
        user,
        order_id,
        body.decision,
        body.reason,
    )
