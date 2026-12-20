"""Financial command API.

Every mutation delegates to :class:`FinanceService`, which posts through the
append-only ledger in the same database transaction. Authorization is explicit:
global administrators may use all endpoints; non-admins need the matching
finance permission granted on the relevant store role.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_current_user
from app.db.session import get_db
from app.models.finance import (
    FinanceChartAccount,
    FinanceCodCollection,
    FinancePaymentIntent,
    FinanceRefund,
    FinanceWebhookEvent,
)
from app.models.identity import User
from app.models.orders import Order
from app.schemas.finance import (
    CashHandoverRequest,
    ChargebackRequest,
    ChartAccountRequest,
    CodCollectionRequest,
    CodDecisionRequest,
    CodReconciliationRequest,
    CommissionAccrualRequest,
    CommissionRuleRequest,
    CourierEarningRequest,
    CourierPayoutRequest,
    CustomerPaymentStartRequest,
    DiscountAllocationRequest,
    FailureRequest,
    IncomeExpenseRequest,
    JournalPostRequest,
    JournalReverseRequest,
    PaymentIntentRequest,
    PeriodCreateRequest,
    ProviderReferenceRequest,
    ReconcilePaymentRequest,
    RefundProcessRequest,
    RefundRequest,
    RefundResolutionRequest,
    ReverseRequest,
    SettlementFailureRequest,
    SettlementPayoutRequest,
    SettlementRequest,
)
from app.services.finance import reconciliation_alerts, reconciliation_scheduler
from app.services.finance.ledger.entries import credit, debit
from app.services.finance.permissions import (
    COD_RECONCILE,
    PAYMENT_MANAGE,
    REFUND_APPROVE,
    REPORT_READ,
    require_finance_store_permission,
)
from app.services.finance.policy import AuthorizationError, Conflict, NotFound
from app.services.finance.reconciliation_scheduler import (
    ControlUnavailable,
    ControlVersionConflict,
)
from app.services.finance.reports import FinanceReports
from app.services.finance.service import FinanceService
from app.services.finance.webhooks import WebhookError, get_adapter
from app.services.payments import PaymentProviderError, PaymentProviderNotConfigured

router = APIRouter(prefix="/finance", tags=["finance"])


# --------------------------------------------------------------------- helpers
def _value(value: Any) -> Any:
    if isinstance(value, (uuid.UUID, Decimal, datetime)):
        return str(value)
    if isinstance(value, bytes):
        return value.hex()
    return value


def serialize(row: Any) -> dict[str, Any]:
    """Serialize a finance ORM row without exposing object internals."""
    mapper = inspect(row).mapper
    return {
        attribute.key: _value(getattr(row, attribute.key))
        for attribute in mapper.column_attrs
    }


_WEBHOOK_RESPONSE_FIELDS = (
    "id",
    "provider_code",
    "event_id",
    "payment_intent_id",
    "sequence",
    "status",
    "error",
    "attempts",
    "next_attempt_at",
    "processed_at",
    "received_at",
)


def serialize_webhook_event(row: FinanceWebhookEvent) -> dict[str, Any]:
    """Return retry metadata only; never echo a retained body or signature."""
    values = serialize(row)
    return {key: values[key] for key in _WEBHOOK_RESPONSE_FIELDS}


def _service(session: Session, actor: str) -> FinanceService:
    return FinanceService(session, actor=actor)


def _order_store(session: Session, order_id: uuid.UUID) -> uuid.UUID:
    store_id = session.scalar(select(Order.store_id).where(Order.id == order_id))
    if store_id is None:
        raise NotFound("Order not found.")
    return store_id


def _validate_cod_courier(session: Session, actor: User, courier_id: uuid.UUID) -> None:
    """Bind a COD collection to an active courier and the authenticated actor.

    A SOFRA admin may record for any active courier. Every other caller must be
    that courier: store staff cannot record collections for arbitrary couriers.
    """
    courier = session.get(User, courier_id)
    if (
        courier is None
        or courier.status != "active"
        or courier.global_role is None
        or courier.global_role.key != "courier"
    ):
        raise AuthorizationError("COD collections require an active courier.")

    actor_role = actor.global_role.key if actor.global_role is not None else None
    if actor_role == "admin":
        return
    if actor_role != "courier" or actor.id != courier_id:
        raise AuthorizationError(
            "Only the assigned courier or a SOFRA admin may record COD collection."
        )


def _intent_store(session: Session, intent_id: uuid.UUID) -> uuid.UUID:
    intent = session.get(FinancePaymentIntent, intent_id)
    if intent is None:
        raise NotFound("Payment intent not found.")
    if intent.store_id is not None:
        return intent.store_id
    return _order_store(session, intent.order_id)


def _refund_store(session: Session, refund_id: uuid.UUID) -> uuid.UUID:
    refund = session.get(FinanceRefund, refund_id)
    if refund is None:
        raise NotFound("Refund not found.")
    return _order_store(session, refund.order_id)


def _require_store(
    session: Session,
    actor: Any,
    store_id: uuid.UUID,
    permission: str,
) -> None:
    require_finance_store_permission(session, actor, store_id, permission)


def _as_posting(item: Any):
    constructor = debit if item.side == "debit" else credit
    return constructor(item.account, item.amount, item.memo)


# -------------------------------------------------------------- configuration
@router.get("/chart")
def list_chart(
    admin=Depends(get_admin_user), session: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    del admin
    rows = session.scalars(
        select(FinanceChartAccount).order_by(FinanceChartAccount.code)
    )
    return [serialize(row) for row in rows]


@router.post("/chart/seed", status_code=status.HTTP_201_CREATED)
def seed_chart(
    admin=Depends(get_admin_user), session: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    return [serialize(row) for row in _service(session, admin.id.hex).seed_chart()]


@router.post("/chart/accounts", status_code=status.HTTP_201_CREATED)
def create_account(
    body: ChartAccountRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).create_account(
        body.code, body.name, body.account_type, body.currency
    )
    session.commit()
    return serialize(row)


@router.get("/periods")
def list_periods(
    admin=Depends(get_admin_user), session: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    return [serialize(row) for row in _service(session, admin.id.hex).periods()]


@router.post("/periods", status_code=status.HTTP_201_CREATED)
def create_period(
    body: PeriodCreateRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).create_period(
        body.name, body.starts_at, body.ends_at
    )
    session.commit()
    return serialize(row)


@router.post("/periods/{period_id}/close")
def close_period(
    period_id: uuid.UUID,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).close_period(period_id)
    session.commit()
    return serialize(row)


# --------------------------------------------------------------------- journal
@router.post("/journal", status_code=status.HTTP_201_CREATED)
def post_journal(
    body: JournalPostRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    # Manual journals are a global finance-control operation: no store role can
    # write directly to the ledger.
    row = _service(session, admin.id.hex).post_journal(
        reference=body.reference,
        postings=[_as_posting(item) for item in body.postings],
        idempotency_key=body.idempotency_key,
        source_type=body.source_type,
        source_id=body.source_id,
        occurred_at=body.occurred_at,
        reason=body.reason,
    )
    session.commit()
    return serialize(row)


@router.get("/journal")
def list_journal(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
    start: datetime | None = None,
    end: datetime | None = None,
    source_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    del admin
    total, rows = FinanceReports(session).journal(
        start=start, end=end, source_type=source_type, limit=limit, offset=offset
    )
    return {"total": total, "rows": rows}


@router.post("/journal/{journal_id}/reverse", status_code=status.HTTP_201_CREATED)
def reverse_journal(
    journal_id: uuid.UUID,
    body: JournalReverseRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    postings = [_as_posting(item) for item in body.postings] if body.postings else None
    row = _service(session, admin.id.hex).reverse_journal(
        journal_id,
        idempotency_key=body.idempotency_key,
        reason=body.reason,
        postings=postings,
    )
    session.commit()
    return serialize(row)


# -------------------------------------------------------------------- payments
@router.post("/payment-intents", status_code=status.HTTP_201_CREATED)
def create_payment_intent(
    body: PaymentIntentRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    store_id = _order_store(session, body.order_id)
    _require_store(session, actor, store_id, PAYMENT_MANAGE)
    row = _service(session, actor.id.hex).create_payment_intent(
        order_id=body.order_id,
        idempotency_key=body.idempotency_key,
        amount=body.amount,
        method=body.method,
        provider_code=body.provider_code,
        metadata=body.metadata,
    )
    session.commit()
    return serialize(row)


@router.post("/payment-intents/customer", status_code=status.HTTP_201_CREATED)
def start_customer_payment(
    body: CustomerPaymentStartRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Customer-facing entry point for Visa or Cash-on-Delivery.

    For Visa, a PayTabs hosted checkout URL is returned. The payment is NOT
    considered successful until PayTabs' signed IPN is received and verified.
    """
    order = session.get(Order, body.order_id)
    if order is None or order.customer_id != actor.id:
        raise HTTPException(status_code=404, detail="Order not found.")

    service = _service(session, actor.id.hex)
    metadata = {"source": "customer", "method": body.method}
    if body.method == "visa":
        try:
            intent, result = service.start_visa_payment(
                order_id=order.id,
                idempotency_key=body.idempotency_key,
                customer_id=actor.id,
                metadata=metadata,
            )
        except PaymentProviderNotConfigured as exc:
            raise HTTPException(
                status_code=503, detail="Visa payments are not configured."
            ) from exc
        except PaymentProviderError as exc:
            # Provider text can echo the request URL, a profile id or a header
            # value. The client gets a stable message; the cause stays server
            # side, and reconciliation owns the unresolved claim.
            raise HTTPException(
                status_code=502,
                detail="The payment provider could not start this payment.",
            ) from exc
        except AuthorizationError as exc:
            # A synchronous provider PAID result could not be verified. The
            # durable claim remains for reconciliation; do not expose provider
            # error text to the client.
            raise HTTPException(
                status_code=502, detail="Provider payment verification failed."
            ) from exc
        checkout_url = (
            result.checkout_url
            if result is not None
            else (intent.metadata_json or {}).get("checkout_url")
        )
    else:
        intent = service.create_payment_intent(
            order_id=order.id,
            idempotency_key=body.idempotency_key,
            amount=None,
            method="cod",
            provider_code=None,
            metadata=metadata,
        )
        checkout_url = None
    session.commit()
    payload = serialize(intent)
    payload["checkout_url"] = checkout_url
    return payload


@router.post("/payment-intents/expire-stale")
def expire_stale_payment_intents(
    limit: int = Query(default=20, ge=1, le=100),
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Bounded local expiry sweep; expiry is never a provider failure verdict."""
    result = _service(session, admin.id.hex).expire_stale_payment_intents(limit=limit)
    session.commit()
    return result.as_dict()


@router.post("/provider/reconciliation")
def reconcile_provider_pending_intents(
    limit: int = Query(default=20, ge=1, le=100),
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Bounded verified provider sweep; no receiver or worker is started."""
    service = _service(session, admin.id.hex)
    payments = service.reconcile_provider_pending_intents(limit=limit)
    refunds = service.reconcile_provider_pending_refunds(limit=limit)
    session.commit()
    payload = payments.as_dict()
    payload["refunds"] = refunds.as_dict()
    return payload


@router.get("/provider/reconciliation/scheduler")
def reconciliation_scheduler_status(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Report the reconciliation scheduler state and its last bounded run.

    The central control row and every worker heartbeat are included, so an
    operator can see whether the whole deployment is paused and which workers
    have observed it. Counts, durations and statuses only: no provider
    reference, amount or customer field is exposed here.
    """
    del admin
    return reconciliation_scheduler.status(session=session)


@router.get("/provider/reconciliation/health")
def reconciliation_health(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Evaluate operational alerts for the reconciliation scheduler.

    Emits deduplicated alert/recovery events through the configured sink (log +
    Prometheus by default) and returns the current alert set. No secrets, no
    payment data and no customer data are part of the answer.
    """
    del admin
    status = reconciliation_scheduler.status(session=session)
    return reconciliation_alerts.health(status, session=session)


def _apply_control_change(
    session: Session,
    *,
    paused: bool,
    actor: str,
    reason: str | None,
    expected_version: int | None,
) -> dict[str, Any]:
    """Shared pause/resume path: database state, never a local flag."""
    try:
        if paused:
            reconciliation_scheduler.pause(
                session,
                actor=actor,
                reason=reason,
                expected_version=expected_version,
            )
        else:
            reconciliation_scheduler.resume(
                session,
                actor=actor,
                reason=reason,
                expected_version=expected_version,
            )
        session.commit()
    except ControlVersionConflict as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ControlUnavailable, ValueError) as exc:
        session.rollback()
        raise HTTPException(
            status_code=503, detail="Scheduler control state is unavailable."
        ) from exc
    return reconciliation_scheduler.status(session=session)


@router.post("/provider/reconciliation/scheduler/pause")
def pause_reconciliation_scheduler(
    reason: str | None = Query(default=None, max_length=256),
    expected_version: int | None = Query(default=None, ge=1),
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Pause scheduled sweeps deployment-wide. Manual sweeps still work.

    Pass ``expected_version`` from a previous status read to make the change a
    compare-and-set: a concurrent operator then gets ``409`` instead of being
    silently overwritten.
    """
    return _apply_control_change(
        session,
        paused=True,
        actor=admin.id.hex,
        reason=reason,
        expected_version=expected_version,
    )


@router.post("/provider/reconciliation/scheduler/resume")
def resume_reconciliation_scheduler(
    reason: str | None = Query(default=None, max_length=256),
    expected_version: int | None = Query(default=None, ge=1),
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Resume scheduled sweeps and clear accumulated failure backoff."""
    return _apply_control_change(
        session,
        paused=False,
        actor=admin.id.hex,
        reason=reason,
        expected_version=expected_version,
    )


@router.get("/payment-intents/{intent_id}")
def get_payment_intent(
    intent_id: uuid.UUID,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_store(session, actor, _intent_store(session, intent_id), PAYMENT_MANAGE)
    intent = session.get(FinancePaymentIntent, intent_id)
    if intent is None:
        raise NotFound("Payment intent not found.")
    return serialize(intent)


@router.get("/payment-intents/{intent_id}/customer")
def get_customer_payment_intent(
    intent_id: uuid.UUID,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.models.orders import Order

    intent = session.get(FinancePaymentIntent, intent_id)
    if intent is None:
        raise NotFound("Payment intent not found.")
    order = session.get(Order, intent.order_id)
    if order is None or order.customer_id != actor.id:
        raise HTTPException(status_code=404, detail="Payment intent not found.")
    payload = serialize(intent)
    payload["checkout_url"] = (intent.metadata_json or {}).get("checkout_url")
    return payload


@router.post("/payment-intents/{intent_id}/capture")
def capture_payment(
    intent_id: uuid.UUID,
    body: ProviderReferenceRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_store(session, actor, _intent_store(session, intent_id), PAYMENT_MANAGE)
    # The request body is only a hint: the provider query is authoritative and
    # must bind reference/cart/order/amount/currency before any paid state.
    row = _service(session, actor.id.hex).capture_payment_verified(
        intent_id, body.provider_reference
    )
    session.commit()
    return serialize(row)


@router.post("/payment-intents/{intent_id}/fail")
def fail_payment(
    intent_id: uuid.UUID,
    body: FailureRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_store(session, actor, _intent_store(session, intent_id), PAYMENT_MANAGE)
    row = _service(session, actor.id.hex).mark_payment_failed(
        intent_id, body.failure_code
    )
    session.commit()
    return serialize(row)


@router.post("/payment-intents/{intent_id}/retry")
def retry_payment(
    intent_id: uuid.UUID,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_store(session, actor, _intent_store(session, intent_id), PAYMENT_MANAGE)
    row = _service(session, actor.id.hex).retry_payment(intent_id)
    session.commit()
    return serialize(row)


@router.post("/payment-intents/{intent_id}/reconcile")
def reconcile_payment(
    intent_id: uuid.UUID,
    body: ReconcilePaymentRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_store(session, actor, _intent_store(session, intent_id), PAYMENT_MANAGE)
    # provider_status is accepted for API compatibility but never trusted; the
    # service re-queries the configured provider and applies its verified state.
    row = _service(session, actor.id.hex).reconcile_verified_payment(
        intent_id, body.provider_reference
    )
    session.commit()
    return serialize(row)


@router.post("/webhooks/paytabs")
async def receive_paytabs_webhook(
    request: Request,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """PayTabs (Jordan) IPN: verify raw HMAC, then verify the provider query."""
    adapter = get_adapter("paytabs")
    try:
        secret = adapter.resolve_secret()
    except WebhookError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    raw = await request.body()
    signature = request.headers.get("Signature") or request.headers.get("signature")
    if not signature:
        raise HTTPException(status_code=400, detail="Missing webhook signature.")

    # The adapter derives event identity from the signed tran_ref; the signature
    # is never used as a dedupe key.
    payload: Any = None
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid webhook body.") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid webhook body.")
    tran_ref = payload.get("tran_ref") or payload.get("transaction_id")
    if not tran_ref:
        raise HTTPException(status_code=400, detail="Missing tran_ref.")

    service = _service(session, "webhook:paytabs")
    try:
        event, created = service.handle_webhook(
            provider_code="paytabs",
            event_id=str(tran_ref),
            raw_body=raw,
            signature_header=signature,
            secret=secret,
            adapter=adapter,
            handler=service.webhook_handler("paytabs"),
        )
    except WebhookError as exc:
        session.commit()  # persist any failure row recorded before the error
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except Exception:
        session.commit()  # the durable failure row must survive the 500
        raise
    session.commit()
    return {"id": str(event.id), "status": event.status, "created": created}


@router.post("/webhooks/{provider_code}")
async def receive_webhook(
    provider_code: str,
    request: Request,
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Provider-authenticated webhook: no admin JWT is accepted or required.

    The registered adapter verifies the raw-byte signature, binds the signed
    event to the provider path and payment intent, deduplicates by provider
    event id and ignores out-of-order sequences before any ledger side effect.
    """
    try:
        adapter = get_adapter(provider_code)
        secret = adapter.resolve_secret()
    except WebhookError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    raw = await request.body()
    event_id = request.headers.get(adapter.event_id_header)
    signature = request.headers.get(adapter.signature_header)
    if not event_id or not signature:
        raise HTTPException(status_code=400, detail="Missing webhook headers.")

    service = _service(session, f"webhook:{provider_code}")
    try:
        event, created = service.handle_webhook(
            provider_code=provider_code,
            event_id=event_id,
            raw_body=raw,
            signature_header=signature,
            secret=secret,
            adapter=adapter,
            handler=service.webhook_handler(provider_code),
        )
    except WebhookError as exc:
        session.commit()  # persist any failure row recorded before the error
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except Exception:
        session.commit()  # the durable failure row must survive the 500
        raise
    session.commit()
    return {"id": str(event.id), "status": event.status, "created": created}


@router.post("/webhooks/events/{event_id}/retry")
def retry_webhook_event(
    event_id: uuid.UUID,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Retry a failed, signed webhook. Never replays an applied event.

    Only global admins or an active owner of the event's store may use this.
    The canonical service re-verifies the retained signature, re-parses the
    body at its original receipt time and re-checks ordering before applying.
    """
    service = _service(session, actor.id.hex)
    try:
        event = service.retry_webhook_event(event_id, acting_user=actor)
    except NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Conflict as exc:
        session.commit()  # a stale event must leave the retry queue durably
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except WebhookError as exc:
        session.commit()  # persist the recorded failure and next backoff
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    except Exception:
        session.commit()
        raise
    session.commit()
    return serialize_webhook_event(event)


@router.post("/webhooks/events/retry-due")
def retry_due_webhook_events(
    limit: int = Query(default=20, ge=1, le=100),
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Bounded operator-driven retry of due events; no worker is started.

    A global admin may retry any due event. A store owner is limited to that
    store's events. ``next_attempt_at IS NULL`` counts as immediately due.
    """
    service = _service(session, actor.id.hex)
    try:
        result = service.retry_due_webhook_events(acting_user=actor, limit=limit)
    except AuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception:
        session.commit()
        raise
    session.commit()
    return result.as_dict()


# --------------------------------------------------------------------- refunds
@router.post("/refunds", status_code=status.HTTP_201_CREATED)
def request_refund(
    body: RefundRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_store(
        session, actor, _intent_store(session, body.payment_intent_id), PAYMENT_MANAGE
    )
    row = _service(session, actor.id.hex).request_refund(
        payment_intent_id=body.payment_intent_id,
        amount=body.amount,
        reason=body.reason,
        commission_policy=body.commission_policy,
        idempotency_key=body.idempotency_key,
        requested_by=str(actor.id),
    )
    session.commit()
    return serialize(row)


@router.post("/refunds/{refund_id}/approve")
def approve_refund(
    refund_id: uuid.UUID,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_store(session, actor, _refund_store(session, refund_id), REFUND_APPROVE)
    row = _service(session, actor.id.hex).approve_refund(refund_id)
    session.commit()
    return serialize(row)


@router.post("/refunds/{refund_id}/process")
def process_refund(
    refund_id: uuid.UUID,
    body: RefundProcessRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Submit an approved refund to PayTabs (provider-backed).

    ``provider_reference`` is accepted for backward compatibility but is never
    treated as evidence: only a verified PayTabs answer can settle the refund.
    ``failure_code`` records a terminal provider-declared failure and moves no
    money.
    """
    _require_store(session, actor, _refund_store(session, refund_id), REFUND_APPROVE)
    service = _service(session, actor.id.hex)
    if body.failure_code:
        row = service.process_refund(refund_id, failure_code=body.failure_code)
    else:
        row = service.submit_refund(refund_id)
    session.commit()
    return serialize(row)


@router.post("/refunds/{refund_id}/reconcile")
def reconcile_refund(
    refund_id: uuid.UUID,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Query PayTabs for one submitted refund; admin-only and evidence-based."""
    row = _service(session, admin.id.hex).reconcile_refund(refund_id)
    session.commit()
    return serialize(row)


@router.post("/refunds/{refund_id}/resolve")
def resolve_ambiguous_refund(
    refund_id: uuid.UUID,
    body: RefundResolutionRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    """Resolve an ambiguous submission without a stored provider reference.

    The body supplies a PayTabs transaction reference to query, never proof of
    success. The service re-verifies cart, original payment, amount, currency
    and definitive status before posting any journal entry.
    """
    row = _service(session, admin.id.hex).resolve_ambiguous_refund(
        refund_id, provider_reference=body.provider_reference
    )
    session.commit()
    return serialize(row)


@router.post("/chargebacks", status_code=status.HTTP_201_CREATED)
def record_chargeback(
    body: ChargebackRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    # A chargeback posts a real expense/cash journal, so it is an explicit
    # adjustment and must not be reachable with only a scoped store role.
    row = _service(session, admin.id.hex).record_chargeback(
        payment_intent_id=body.payment_intent_id,
        provider_case_id=body.provider_case_id,
        amount=body.amount,
        reason=body.reason,
    )
    session.commit()
    return serialize(row)


# --------------------------------------------------------- commissions/stores
@router.post("/commission-rules", status_code=status.HTTP_201_CREATED)
def create_commission_rule(
    body: CommissionRuleRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).create_commission_rule(**body.model_dump())
    session.commit()
    return serialize(row)


@router.post("/commissions/{order_id}", status_code=status.HTTP_201_CREATED)
def accrue_commission(
    order_id: uuid.UUID,
    body: CommissionAccrualRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).accrue_commission(
        order_id,
        gross_amount=body.gross_amount,
        occurred_at=body.occurred_at,
        rule_id=body.rule_id,
    )
    session.commit()
    return serialize(row)


@router.post("/settlements", status_code=status.HTTP_201_CREATED)
def create_settlement(
    body: SettlementRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).create_settlement(
        store_id=body.store_id,
        starts_at=body.starts_at,
        ends_at=body.ends_at,
        idempotency_key=body.idempotency_key,
    )
    session.commit()
    return serialize(row)


@router.post("/settlements/{settlement_id}/approve")
def approve_settlement(
    settlement_id: uuid.UUID,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).approve_settlement(settlement_id)
    session.commit()
    return serialize(row)


@router.post("/settlements/{settlement_id}/pay")
def pay_settlement(
    settlement_id: uuid.UUID,
    body: SettlementPayoutRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).pay_settlement(
        settlement_id, body.payout_reference
    )
    session.commit()
    return serialize(row)


@router.post("/settlements/{settlement_id}/fail")
def fail_settlement(
    settlement_id: uuid.UUID,
    body: SettlementFailureRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).fail_settlement(
        settlement_id, body.failure_reason
    )
    session.commit()
    return serialize(row)


# ------------------------------------------------------------------------- COD
@router.post("/cod/collections", status_code=status.HTTP_201_CREATED)
def record_cod_collection(
    body: CodCollectionRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    _validate_cod_courier(session, actor, body.courier_id)
    actor_role = actor.global_role.key if actor.global_role is not None else None
    if actor_role != "courier":
        _require_store(
            session, actor, _order_store(session, body.order_id), COD_RECONCILE
        )
    row = _service(session, actor.id.hex).record_cod_collection(
        order_id=body.order_id,
        courier_id=body.courier_id,
        collected_amount=body.collected_amount,
        collected_at=body.collected_at,
    )
    session.commit()
    return serialize(row)


@router.post("/cod/handovers", status_code=status.HTTP_201_CREATED)
def record_handover(
    body: CashHandoverRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    service = _service(session, actor.id.hex)
    for collection_id in body.collection_ids:
        collection = session.get(FinanceCodCollection, collection_id)
        if collection is None:
            raise NotFound("COD collection not found.")
        _require_store(
            session,
            actor,
            _order_store(session, collection.order_id),
            COD_RECONCILE,
        )
    row = service.record_handover(
        courier_id=body.courier_id,
        collection_ids=body.collection_ids,
        handed_amount=body.handed_amount,
        handed_at=body.handed_at,
        idempotency_key=body.idempotency_key,
    )
    session.commit()
    return serialize(row)


@router.post("/cod/reconciliations", status_code=status.HTTP_201_CREATED)
def reconcile_cod(
    body: CodReconciliationRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).reconcile_cod(**body.model_dump())
    session.commit()
    return serialize(row)


@router.post("/cod/reconciliations/{reconciliation_id}/approve")
def approve_cod_reconciliation(
    reconciliation_id: uuid.UUID,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).approve_cod_reconciliation(
        reconciliation_id, actor=admin.id.hex
    )
    session.commit()
    return serialize(row)


@router.post("/cod/reconciliations/{reconciliation_id}/reject")
def reject_cod_reconciliation(
    reconciliation_id: uuid.UUID,
    body: CodDecisionRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).reject_cod_reconciliation(
        reconciliation_id, reason=body.reason, actor=admin.id.hex
    )
    session.commit()
    return serialize(row)


@router.post("/cod/reconciliations/{reconciliation_id}/cancel")
def cancel_cod_reconciliation(
    reconciliation_id: uuid.UUID,
    body: CodDecisionRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).cancel_cod_reconciliation(
        reconciliation_id, reason=body.reason, actor=admin.id.hex
    )
    session.commit()
    return serialize(row)


# -------------------------------------------------------------- courier money
@router.post("/courier-earnings", status_code=status.HTTP_201_CREATED)
def record_courier_earning(
    body: CourierEarningRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    from app.services.finance.policy import CourierSplit

    split = CourierSplit(
        courier_share=body.courier_share,
        incentive=body.incentive,
        deduction=body.deduction,
    )
    row = _service(session, admin.id.hex).record_courier_earning(
        courier_id=body.courier_id,
        delivery_ref=body.delivery_ref,
        fee_total=body.fee_total,
        split=split,
        order_id=body.order_id,
        occurred_at=body.occurred_at,
    )
    session.commit()
    return serialize(row)


@router.post("/courier-earnings/payout")
def pay_courier_earnings(
    body: CourierPayoutRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = _service(session, admin.id.hex).pay_courier_earnings(
        courier_id=body.courier_id, earning_ids=body.earning_ids
    )
    session.commit()
    return [serialize(row) for row in rows]


# ------------------------------------------------------------ discounts/other
@router.post("/discounts", status_code=status.HTTP_201_CREATED)
def allocate_discount(
    body: DiscountAllocationRequest,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_store(session, actor, _order_store(session, body.order_id), PAYMENT_MANAGE)
    row = _service(session, actor.id.hex).allocate_discount(**body.model_dump())
    session.commit()
    return serialize(row)


@router.post("/income-expense", status_code=status.HTTP_201_CREATED)
def create_income_expense(
    body: IncomeExpenseRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).create_income_expense(**body.model_dump())
    session.commit()
    return serialize(row)


@router.post("/income-expense/{record_id}/approve")
def approve_income_expense(
    record_id: uuid.UUID,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).approve_income_expense(record_id)
    session.commit()
    return serialize(row)


@router.post("/income-expense/{record_id}/post")
def post_income_expense(
    record_id: uuid.UUID,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).post_income_expense(record_id)
    session.commit()
    return serialize(row)


@router.post("/income-expense/{record_id}/reverse")
def reverse_income_expense(
    record_id: uuid.UUID,
    body: ReverseRequest,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _service(session, admin.id.hex).reverse_income_expense(record_id, body.reason)
    session.commit()
    return serialize(row)


# ---------------------------------------------------------------------- reports
@router.get("/reports/overview")
def overview(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).overview(start, end)


@router.get("/reports/trial-balance")
def trial_balance(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
    as_of: datetime | None = None,
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).trial_balance(as_of)


@router.get("/reports/revenue")
def revenue_report(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).revenue_report(start, end)


@router.get("/reports/expenses")
def expense_report(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).expense_report(start, end)


@router.get("/reports/profit-loss")
def profit_loss(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).profit_loss(start, end)


@router.get("/reports/cash-flow")
def cash_flow(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).cash_flow(start, end)


@router.get("/reports/receivables")
def receivables(
    admin=Depends(get_admin_user), session: Session = Depends(get_db)
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).receivables()


@router.get("/reports/payables")
def payables(
    admin=Depends(get_admin_user), session: Session = Depends(get_db)
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).payables()


@router.get("/reports/restaurant/{store_id}")
def restaurant_statement(
    store_id: uuid.UUID,
    actor=Depends(get_current_user),
    session: Session = Depends(get_db),
    branch_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    _require_store(session, actor, store_id, REPORT_READ)
    return FinanceReports(session).restaurant_statement(store_id, branch_id)


@router.get("/reports/courier/{courier_id}")
def courier_statement(
    courier_id: uuid.UUID,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).courier_statement(courier_id)


@router.get("/reports/customer/{customer_id}")
def customer_statement(
    customer_id: uuid.UUID,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).customer_statement(customer_id)


@router.get("/audit-log")
def audit_log(
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
    action: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    del admin
    return FinanceReports(session).audit_log(limit=limit, offset=offset, action=action)


@router.get("/exports/{kind}")
def export_report(
    kind: str,
    admin=Depends(get_admin_user),
    session: Session = Depends(get_db),
    format: str = Query(default="csv", pattern="^(csv|pdf)$"),
    start: datetime | None = None,
    end: datetime | None = None,
):
    """Export a tabular report.

    PDFs use real Arabic RTL text and an embedded OFL font.
    """
    del admin
    reports = FinanceReports(session)
    if kind == "trial-balance":
        data, columns = (
            reports.trial_balance(),
            ["account", "name", "debit", "credit", "net"],
        )
        rows = data["rows"]
    elif kind == "revenue":
        data, columns = reports.revenue_report(start, end), ["account", "amount"]
        rows = data["rows"]
    elif kind == "expenses":
        data, columns = reports.expense_report(start, end), ["account", "amount"]
        rows = data["rows"]
    elif kind == "profit-loss":
        data, columns = reports.profit_loss(start, end), ["account", "amount"]
        rows = (
            [{"account": "total_revenue", "amount": data["total_revenue"]}]
            + data["revenue"]
            + [{"account": "total_expenses", "amount": data["total_expenses"]}]
            + data["expenses"]
            + [{"account": "net_profit", "amount": data["net_profit"]}]
        )
    elif kind == "cash-flow":
        data = reports.cash_flow(start, end)
        columns = ["cash_in", "cash_out", "net_cash_flow"]
        rows = [{key: data[key] for key in columns}]
    elif kind == "payables":
        data = reports.payables()
        columns = ["restaurant", "courier", "total"]
        rows = [{key: data[key] for key in columns}]
    elif kind == "audit-log":
        data, columns = (
            reports.audit_log(limit=500),
            ["id", "action", "entity_type", "entity_id", "actor", "occurred_at"],
        )
        rows = data["rows"]
    else:
        raise NotFound("Unknown report export.")
    if format == "csv":
        return Response(
            content=reports.csv_export(rows, columns),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{kind}.csv"'},
        )
    return Response(
        content=reports.pdf_export(kind, rows, columns),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{kind}.pdf"'},
    )
