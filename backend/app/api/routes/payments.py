"""Payment attempt, PayTabs callback and return-page routes."""

from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.identity import User
from app.models.ordering import OrderPayment
from app.schemas.ordering import PaymentAttemptResponse
from app.services.order_payments import (
    create_attempt,
    payment_response,
    reconcile_attempt,
    refresh_latest,
    verify_callback_signature,
)
from app.services.payments import PaymentProviderError, PaymentProviderNotConfigured

logger = logging.getLogger(__name__)

router = APIRouter(tags=["payments"], include_in_schema=True)


@router.post(
    "/orders/{order_id}/payments",
    response_model=PaymentAttemptResponse,
    status_code=201,
)
def post_order_payment(
    order_id: uuid.UUID,
    idempotency_key: str = Header(alias="Idempotency-Key", max_length=128),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PaymentAttemptResponse:
    return create_attempt(session, user, order_id, idempotency_key)


@router.get(
    "/orders/{order_id}/payment",
    response_model=PaymentAttemptResponse | None,
)
def get_order_payment(
    order_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PaymentAttemptResponse | None:
    return refresh_latest(session, user, order_id)


@router.post("/payments/paytabs/callback")
async def paytabs_callback(
    request: Request,
    signature: str | None = Header(default=None, alias="Signature"),
    session: Session = Depends(get_db),
) -> dict[str, str]:
    raw = await request.body()
    if not raw or not signature:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing callback signature.",
        )
    try:
        from app.services.order_payments import provider_from_incoming

        provider = provider_from_incoming()
    except HTTPException:
        raise
    if not verify_callback_signature(provider, raw, signature):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid callback signature.",
        )
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid callback payload.",
        ) from exc
    tran_ref = payload.get("tran_ref") if isinstance(payload, dict) else None
    if not isinstance(tran_ref, str) or not tran_ref:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing transaction reference.",
        )
    payment = session.scalar(
        select(OrderPayment).where(
            OrderPayment.provider_reference == tran_ref
        )
    )
    if payment is None:
        # A validly signed callback for a transaction SOFRA never created is
        # acknowledged (no retry storm) but changes nothing.
        logger.warning("Signed PayTabs callback for unknown transaction")
        return {"status": "ignored"}
    try:
        reconcile_attempt(session, payment, actor_type="system")
    except (PaymentProviderError, PaymentProviderNotConfigured) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The payment provider is unavailable.",
        ) from exc
    return {"status": "ok"}


@router.get("/payments/paytabs/return", response_class=HTMLResponse)
def paytabs_return(
    tran_ref: str = Query(min_length=1, max_length=64),
    session: Session = Depends(get_db),
) -> HTMLResponse:
    payment = session.scalar(
        select(OrderPayment).where(
            OrderPayment.provider_reference == tran_ref
        )
    )
    if payment is None:
        return HTMLResponse(
            "<html dir='rtl'><body><h1>الدفع غير معروف</h1></body></html>",
            status_code=404,
        )
    # The redirect is never trusted for the outcome. This queries PayTabs and
    # only then updates SOFRA; the same reconciliation path serves callbacks.
    try:
        reconciled = reconcile_attempt(
            session, payment, actor_type="system"
        )
    except HTTPException as exc:
        return HTMLResponse(
            "<html dir='rtl'><body><h1>تعذر تأكيد الدفع</h1>"
            f"<p>{exc.status_code}</p><p>يمكنك العودة إلى التطبيق والمحاولة "
            "مرة أخرى.</p></body></html>",
            status_code=502,
        )
    return HTMLResponse(
        "<html dir='rtl'><body style='font-family:sans-serif;text-align:center;"
        "padding:48px'><h1>SOFRA</h1>"
        f"<h2>حالة الدفع: {reconciled.status}</h2>"
        "<p>يمكنك العودة إلى تطبيق SOFRA لمتابعة طلبك.</p></body></html>"
    )
