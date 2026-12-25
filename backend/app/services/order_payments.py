"""Order-linked payment attempts and authoritative PayTabs reconciliation.

The provider is only ever asked to charge the server-calculated order total in
JOD. Browser redirects and callback bodies are hints: every state change is
derived from a server-side ``payment/query`` response and checked against the
stored attempt (provider reference, cart/order id, amount and currency).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.identity import User
from app.models.ordering import OrderPayment
from app.models.orders import Order
from app.schemas.ordering import PaymentAttemptResponse
from app.services.orders import append_order_event, require_customer
from app.services.payments import (
    PaymentIntentRequest,
    PaymentProvider,
    PaymentProviderError,
    PaymentProviderNotConfigured,
    get_payment_provider,
)

logger = logging.getLogger(__name__)

_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_PROVIDER_STATUS = {
    "authorised": "paid",
    "paid": "paid",
    "pending": "pending",
    "cancelled": "cancelled",
    "failed": "failed",
    "declined": "failed",
    "expired": "expired",
    "unknown": "unknown",
}
_TERMINAL = frozenset({"paid", "failed", "expired", "cancelled"})
_ACTIVE = frozenset({"created", "pending"})


def _normalize_key(key: str) -> str:
    normalized = key.strip()
    if not _IDEMPOTENCY_KEY.fullmatch(normalized):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "Idempotency-Key may contain only letters, digits, dot, "
                "underscore, colon and hyphen."
            ),
        )
    return normalized


def _provider() -> PaymentProvider:
    try:
        return get_payment_provider()
    except PaymentProviderNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Card payments are not configured yet.",
        ) from exc
    except PaymentProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Card payments are not available.",
        ) from exc


def payment_response(payment: OrderPayment) -> PaymentAttemptResponse:
    return PaymentAttemptResponse.model_validate(payment)


def verify_callback_signature(
    provider: PaymentProvider, raw_body: bytes, signature: str
) -> bool:
    """Verify PayTabs' ``Signature`` header (HMAC-SHA256, server key).

    The key is never logged. The implementation lives on the provider because
    it owns the merchant secret; callers only see a boolean.
    """

    verifier = getattr(provider, "verify_callback_signature", None)
    if verifier is None:
        return False
    return bool(verifier(raw_body, signature))


def callback_signature(provider: PaymentProvider, raw_body: bytes) -> str | None:
    """Test/diagnostic helper; production code only verifies signatures."""

    signer = getattr(provider, "callback_signature", None)
    return signer(raw_body) if signer is not None else None


def _locked_order(session: Session, order_id: uuid.UUID) -> Order:
    order = session.scalar(
        select(Order).where(Order.id == order_id).with_for_update()
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


def _customer_locked_order(
    session: Session, customer: User, order_id: uuid.UUID
) -> Order:
    require_customer(customer)
    order = _locked_order(session, order_id)
    if order.customer_id != customer.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    return order


def _latest_payment(session: Session, order_id: uuid.UUID) -> OrderPayment | None:
    return session.scalar(
        select(OrderPayment)
        .where(OrderPayment.order_id == order_id)
        .order_by(OrderPayment.created_at.desc(), OrderPayment.id.desc())
        .limit(1)
    )


def create_attempt(
    session: Session,
    customer: User,
    order_id: uuid.UUID,
    idempotency_key: str,
) -> PaymentAttemptResponse:
    normalized = _normalize_key(idempotency_key)
    order = _customer_locked_order(session, customer, order_id)
    if order.payment_method != "card":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order is not a card-payment order.",
        )
    if order.payment_status == "paid":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This order is already paid.",
        )
    if order.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Payment can only be started while the order is pending.",
        )

    existing = session.scalar(
        select(OrderPayment).where(
            OrderPayment.order_id == order.id,
            OrderPayment.idempotency_key == normalized,
        )
    )
    if existing is not None:
        return payment_response(existing)

    # Never create two live provider transactions for one order. Returning the
    # existing hosted page is safe: creating another could charge twice.
    active = session.scalar(
        select(OrderPayment)
        .where(
            OrderPayment.order_id == order.id,
            OrderPayment.status.in_(_ACTIVE | {"unknown"}),
        )
        .order_by(OrderPayment.created_at.desc())
        .limit(1)
    )
    if active is not None:
        return payment_response(active)

    provider = _provider()
    try:
        intent = provider.create_intent(
            PaymentIntentRequest(
                order_id=order.id,
                amount=order.total,
                currency=order.currency,
                idempotency_key=normalized,
            )
        )
    except (PaymentProviderError, PaymentProviderNotConfigured) as exc:
        logger.warning(
            "PayTabs create_intent failed for order %s (%s)",
            order.id,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The payment provider could not start this payment.",
        ) from exc
    if not intent.provider_reference or not intent.checkout_url:
        logger.error(
            "PayTabs returned an incomplete intent for order %s", order.id
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The payment provider returned an invalid payment page.",
        )

    payment = OrderPayment(
        order_id=order.id,
        provider="paytabs",
        provider_reference=intent.provider_reference,
        cart_reference=str(order.id),
        amount=order.total,
        currency=order.currency,
        status="pending",
        checkout_url=intent.checkout_url,
        idempotency_key=normalized,
    )
    session.add(payment)
    order.payment_status = "pending"
    append_order_event(
        session,
        order,
        customer,
        "customer",
        "payment_status_transition",
        previous_status=order.status,
        new_status=order.status,
        reason="Card payment page created.",
        event_metadata={
            "payment_status": "pending",
            "payment_id": str(payment.id),
            "method": "paytabs",
        },
    )
    session.flush()
    return payment_response(payment)


def _apply_provider_status(
    session: Session,
    payment: OrderPayment,
    order: Order,
    provider_status: str,
    *,
    actor: User | None,
    actor_type: str,
    reason: str | None = None,
) -> None:
    new_status = _PROVIDER_STATUS.get(provider_status, "unknown")
    if payment.status == "paid":
        # A paid attempt is final. Delayed/failed notifications must never
        # undo a confirmed payment; refunds are a separate operation.
        return
    if new_status == payment.status:
        return
    previous_order_payment = order.payment_status
    payment.status = new_status
    if new_status == "paid":
        payment.paid_at = datetime.now(timezone.utc)
        order.payment_status = "paid"
    elif new_status in {"failed", "expired", "cancelled"}:
        order.payment_status = "failed"
    elif new_status in {"pending", "unknown"}:
        order.payment_status = "pending"
    if reason:
        payment.failure_reason = reason[:500]
    append_order_event(
        session,
        order,
        actor,
        actor_type,
        "payment_status_transition",
        previous_status=order.status,
        new_status=order.status,
        reason="Provider payment status updated.",
        event_metadata={
            "payment_status": new_status,
            "previous_payment_status": previous_order_payment,
            "payment_id": str(payment.id),
            "method": "paytabs",
        },
    )
    session.flush()


def reconcile_attempt(
    session: Session,
    payment: OrderPayment,
    *,
    actor: User | None = None,
    actor_type: str = "system",
) -> PaymentAttemptResponse:
    """Query the provider and apply an idempotent, validated transition."""

    if payment.status == "paid":
        return payment_response(payment)
    if not payment.provider_reference:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The payment attempt has no provider reference.",
        )
    order = _locked_order(session, payment.order_id)
    provider = _provider()
    try:
        intent = provider.get_intent(payment.provider_reference)
    except PaymentProviderError as exc:
        logger.warning(
            "PayTabs query failed for payment %s (%s)",
            payment.id,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The payment status could not be confirmed yet.",
        ) from exc

    if intent.provider_reference != payment.provider_reference:
        logger.error("PayTabs answered with a different tran_ref")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The payment provider returned an invalid response.",
        )
    cart_reference = getattr(intent, "cart_reference", None)
    if cart_reference is not None and cart_reference != str(order.id):
        logger.error("PayTabs cart reference did not match the order")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The payment does not belong to this order.",
        )
    if intent.amount is not None and Decimal(intent.amount) != payment.amount:
        logger.error("PayTabs amount mismatch for payment %s", payment.id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The paid amount does not match the order total.",
        )
    if intent.currency is not None and intent.currency.upper() != payment.currency:
        logger.error("PayTabs currency mismatch for payment %s", payment.id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The paid currency does not match the order currency.",
        )

    _apply_provider_status(
        session,
        payment,
        order,
        intent.status,
        actor=actor,
        actor_type=actor_type,
    )
    return payment_response(payment)


def refresh_latest(
    session: Session,
    customer: User,
    order_id: uuid.UUID,
    *,
    reconcile: bool = True,
) -> PaymentAttemptResponse | None:
    require_customer(customer)
    order = session.scalar(
        select(Order).where(
            Order.id == order_id, Order.customer_id == customer.id
        )
    )
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    payment = _latest_payment(session, order.id)
    if payment is None:
        return None
    if reconcile and payment.status in _ACTIVE | {"unknown"}:
        return reconcile_attempt(session, payment, actor=customer, actor_type="customer")
    return payment_response(payment)


def reconcile_by_provider_reference(
    session: Session, provider_reference: str, *, signature_verified: bool
) -> PaymentAttemptResponse:
    if not provider_reference:
        raise HTTPException(status_code=404, detail="Payment not found.")
    payment = session.scalar(
        select(OrderPayment).where(
            OrderPayment.provider_reference == provider_reference
        )
    )
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found.")
    if not signature_verified:
        # The query is still authoritative, but an unsigned caller must not be
        # able to trigger reconciliation writes for arbitrary references.
        raise HTTPException(status_code=401, detail="Invalid callback signature.")
    return reconcile_attempt(session, payment, actor_type="system")


def provider_from_incoming() -> PaymentProvider:
    return _provider()


def constant_time_signature_matches(expected: str | None, received: str) -> bool:
    if not expected:
        return False
    return hmac.compare_digest(expected, received.strip())


def sha256_hex(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()
