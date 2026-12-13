"""Delivery failure, out-of-address hand-over and administrative exceptions.

Owner decisions implemented here:

* **A1** - ``delivery_failed`` is an independent outcome with five approved
  reasons. It never marks the order delivered, never cancels it, never touches
  payments/COD/loyalty, and always opens an administrative review with a
  complete audit trail.
* **A2** - pickup, complete and delivery-failed accept a server-side
  ``Idempotency-Key``; a replay answers from the recorded transition and a key
  reused with a different payload is refused.
* **A6** - an out-of-address hand-over is *recorded*, never blocked on GPS
  alone. The server measures the distance from its own accepted fix and reports
  ``unknown`` when no approved tolerance exists; the courier supplies the reason
  and the exception is visible to administration.
* **A7** - a device that cannot produce a stop confirmation is never bypassed by
  the courier. A separately authorized administrator approves or rejects the
  exception, and the approval is a permission record, not location evidence.

Every mutation takes the order row lock first and then the delivery row, the same
order ``delivery_tracking`` uses, so concurrent courier actions on one order are
serialised instead of racing.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.delivery import OrderDelivery
from app.models.delivery_exceptions import (
    FAILURE_REASONS,
    DeliveryFailure,
    DeliveryFailureReview,
    DeliveryGpsException,
    DeliveryGpsExceptionAuthorization,
    DeliveryLocationException,
)
from app.models.identity import User
from app.models.orders import Order
from app.schemas.delivery_exceptions import (
    DeliveryFailureQueueItem,
    DeliveryFailureResponse,
    DeliveryGpsExceptionResponse,
    DeliveryLocationExceptionResponse,
)
from app.schemas.delivery_tracking import DeliveryTrackingResponse
from app.services import delivery_idempotency as idempotency
from app.services import delivery_tracking as tracking
from app.services.throttling import acquire_transaction_locks

GPS_EXCEPTION_APPROVED = "approved"
GPS_EXCEPTION_REJECTED = "rejected"
GPS_EXCEPTION_PENDING = "pending"

FAILURE_UPHELD = "upheld"
FAILURE_REOPENED = "reopened"

PROXIMITY_WITHIN = "within"
PROXIMITY_OUTSIDE = "outside"
PROXIMITY_UNKNOWN = "unknown"

REASON_ALREADY_FAILED = "delivery_already_failed"
REASON_NOT_PICKED_UP = "delivery_not_picked_up"
REASON_ALREADY_REVIEWED = "delivery_failure_already_reviewed"
REASON_ADDRESS_UNKNOWN = "delivery_address_unknown"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _conflict(detail: str, *, code: str | None = None) -> HTTPException:
    headers = {"X-Sofra-Reason": code} if code is not None else None
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT, detail=detail, headers=headers
    )


def _unprocessable(detail: str, *, code: str | None = None) -> HTTPException:
    headers = {"X-Sofra-Reason": code} if code is not None else None
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail=detail,
        headers=headers,
    )


def _not_found(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=detail)


def _audit(
    session: Session,
    actor: User,
    action: str,
    entity_type: str,
    entity_id: str,
    *,
    reason: str | None = None,
    detail: dict | None = None,
) -> None:
    """Append one audit event (finance audit log, already append-only).

    Only identifiers, reasons and states are recorded. No phone number, address
    coordinate or free customer text is copied into the audit trail.
    """
    from app.services.finance.service import FinanceService

    FinanceService(session, actor=actor.id.hex).audit(
        action, entity_type, entity_id, reason=reason, detail=detail
    )


# --------------------------------------------------------------------------
# Proximity (A6)
# --------------------------------------------------------------------------


def proximity(order: Order, delivery: OrderDelivery) -> dict:
    """Server-measured hand-over distance and the verdict it supports.

    Delegates to :func:`app.services.delivery_tracking.proximity` so the same
    figure appears in the tracking payload and in the recorded exception.
    """
    return tracking.proximity(order, delivery)


# --------------------------------------------------------------------------
# Delivery failure (A1)
# --------------------------------------------------------------------------


def _failure_response(
    failure: DeliveryFailure, *, replay: bool = False
) -> DeliveryFailureResponse:
    return DeliveryFailureResponse(
        order_id=failure.order_id,
        courier_id=failure.courier_id,
        reason=failure.reason,
        note=failure.note,
        status=failure.status,
        reported_at=failure.reported_at,
        reviewed_by_user_id=failure.reviewed_by_user_id,
        reviewed_at=failure.reviewed_at,
        review_note=failure.review_note,
        location_exception_id=failure.location_exception_id,
        idempotent_replay=replay,
    )


def _failure_payload(
    reason: str, note: str | None, location_exception_id: uuid.UUID | None
) -> dict:
    return {
        "operation": idempotency.OPERATION_DELIVERY_FAILED,
        "reason": reason,
        "note": note or "",
        "location_exception_id": (
            str(location_exception_id) if location_exception_id is not None else None
        ),
    }


def fail_delivery(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    *,
    reason: str,
    note: str | None,
    idempotency_key: str | None = None,
    location_exception_id: uuid.UUID | None = None,
) -> DeliveryTrackingResponse:
    """Record "could not deliver" for the assigned courier.

    The order ends in ``delivery_failed`` and the delivery row in the matching
    state; nothing else moves. A retry with the same key (or without a key but
    with the identical reason) returns the recorded outcome instead of writing a
    second failure.
    """
    tracking._require_tracking_mode(session)
    order = tracking._order_for_update(session, order_id)
    tracking._live_rejects_test_order(order)
    delivery = tracking._delivery_for_update(session, order_id)
    tracking._require_assigned_courier(delivery, actor)

    if reason not in FAILURE_REASONS:
        raise _unprocessable(
            "reason must be one of: " + ", ".join(FAILURE_REASONS),
            code="delivery_failure_reason_invalid",
        )
    clean_note = (note or "").strip() or None
    if reason == "other" and clean_note is None:
        raise _unprocessable(
            "A note is required when the failure reason is 'other'.",
            code="delivery_failure_note_required",
        )

    payload = _failure_payload(reason, clean_note, location_exception_id)
    key = idempotency.normalize_key(idempotency_key)
    replay = idempotency.begin(
        session,
        courier_id=actor.id,
        operation=idempotency.OPERATION_DELIVERY_FAILED,
        key=key,
        payload=payload,
    )
    if replay is not None:
        return tracking._tracking_response(session, order, delivery).model_copy(
            update={"idempotent_replay": True}
        )

    exception: DeliveryLocationException | None = None
    if location_exception_id is not None:
        exception = session.scalar(
            select(DeliveryLocationException).where(
                DeliveryLocationException.id == location_exception_id
            )
        )
        if (
            exception is None
            or exception.order_id != order.id
            or exception.courier_id != actor.id
        ):
            raise _not_found("Location exception not found for this delivery.")

    existing = session.scalar(
        select(DeliveryFailure).where(DeliveryFailure.order_id == order.id)
    )
    if delivery.state == "delivery_failed":
        if existing is not None and existing.reason == reason:
            # Same outcome reported twice without a key: answer the record
            # instead of writing a second failure row.
            return tracking._tracking_response(session, order, delivery)
        raise _conflict(
            "This delivery was already reported as failed with another reason.",
            code=REASON_ALREADY_FAILED,
        )
    if delivery.state != "picked_up":
        raise _conflict(
            "Only a picked-up delivery can be reported as failed.",
            code=REASON_NOT_PICKED_UP,
        )
    if order.cancel_request_status == "pending":
        raise _conflict(
            "Resolve the pending cancellation request before reporting a failure."
        )

    tracking._transition(
        session,
        order,
        actor,
        "delivery_failed",
        actor_type="courier",
        event_type="delivery_failed",
        reason=f"reason:{reason}" + (f";note:{clean_note}" if clean_note else ""),
    )
    delivery.state = "delivery_failed"
    failure = DeliveryFailure(
        order_id=order.id,
        courier_id=actor.id,
        reason=reason,
        note=clean_note,
        status="pending_review",
        reported_at=_now(),
        location_exception_id=exception.id if exception is not None else None,
    )
    session.add(failure)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        # A concurrent report won the unique(order_id) race: keep its row.
        failure = session.scalar(
            select(DeliveryFailure).where(DeliveryFailure.order_id == order.id)
        )
        if failure is None:  # pragma: no cover - unique violation implies a row
            raise
    _audit(
        session,
        actor,
        "delivery.failed",
        "order_delivery",
        str(delivery.id),
        reason=reason,
        detail={
            "order_id": str(order.id),
            "courier_id": str(actor.id),
            "failure_id": str(failure.id),
            "note_recorded": clean_note is not None,
            "financial_movement": "none",
            "order_cancelled": "false",
        },
    )
    session.flush()
    idempotency.record(
        session,
        courier_id=actor.id,
        order_id=order.id,
        operation=idempotency.OPERATION_DELIVERY_FAILED,
        key=key,
        payload=payload,
        order_status=order.status,
        delivery_state=delivery.state,
    )
    session.flush()
    return tracking._tracking_response(session, order, delivery)


def review_failure(
    session: Session,
    admin: User,
    order_id: uuid.UUID,
    *,
    decision: str,
    reason: str,
) -> DeliveryFailureResponse:
    """Record the single administrative decision for a failed delivery.

    ``upheld`` keeps the trip closed as failed. ``reopened`` returns the order to
    ``out_for_delivery`` so the trip can be retried; it still performs no
    financial movement. Both are immutable: a second, different decision is a
    409, and the original failure row keeps its reason, note, courier and time.
    """
    if not tracking._is_admin(admin):
        raise tracking._forbidden(
            "Delivery failure review requires a SOFRA administrator."
        )
    if decision not in {FAILURE_UPHELD, FAILURE_REOPENED}:
        raise _unprocessable("decision must be 'upheld' or 'reopened'.")
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise _unprocessable("A review reason is required.")

    order = tracking._order_for_update(session, order_id)
    failure = session.scalar(
        select(DeliveryFailure)
        .where(DeliveryFailure.order_id == order.id)
        .with_for_update()
    )
    if failure is None:
        raise _not_found("This order has no delivery failure to review.")
    delivery = session.scalar(
        select(OrderDelivery)
        .where(OrderDelivery.order_id == order.id)
        .with_for_update()
    )
    if delivery is None:  # pragma: no cover - a failure implies a delivery
        raise _not_found("No courier is assigned.")

    existing = session.scalar(
        select(DeliveryFailureReview).where(
            DeliveryFailureReview.failure_id == failure.id
        )
    )
    if existing is not None:
        if existing.decision != decision:
            raise _conflict(
                "This delivery failure already has a different decision.",
                code=REASON_ALREADY_REVIEWED,
            )
        return _failure_response(failure, replay=True)

    if delivery.state != "delivery_failed":
        raise _conflict(
            "This delivery is not in the failed state.",
            code="delivery_not_failed",
        )

    moment = _now()
    if decision == FAILURE_REOPENED:
        # Deliberately explicit instead of going through the store transition
        # map: reopening a failed trip is an administrative act with its own
        # permission boundary, not a normal status change.
        previous_status = order.status
        order.status = "out_for_delivery"
        tracking._event(
            session,
            order,
            admin,
            "admin",
            "delivery_failure_reviewed",
            previous_status,
            order.status,
            reason="reopened:" + clean_reason,
        )
        delivery.state = "picked_up"
        failure.status = FAILURE_REOPENED
    else:
        failure.status = FAILURE_UPHELD
        tracking._event(
            session,
            order,
            admin,
            "admin",
            "delivery_failure_reviewed",
            order.status,
            order.status,
            reason="upheld:" + clean_reason,
        )
    failure.reviewed_by_user_id = admin.id
    failure.reviewed_at = moment
    failure.review_note = clean_reason
    review = DeliveryFailureReview(
        failure_id=failure.id,
        order_id=order.id,
        decision=decision,
        reason=clean_reason,
        actor_user_id=admin.id,
        created_at=moment,
    )
    session.add(review)
    _audit(
        session,
        admin,
        "delivery.failure_reviewed",
        "delivery_failure",
        str(failure.id),
        reason=clean_reason,
        detail={
            "order_id": str(order.id),
            "decision": decision,
            "courier_id": str(failure.courier_id),
            "financial_movement": "none",
        },
    )
    session.flush()
    return _failure_response(failure)


def list_failures(session: Session, admin: User, *, status_filter: str | None = None):
    """Administrative review queue. Never includes customer coordinates."""
    if not tracking._is_admin(admin):
        raise tracking._forbidden(
            "Delivery failure review requires a SOFRA administrator."
        )
    query = select(DeliveryFailure, Order).join(
        Order, Order.id == DeliveryFailure.order_id
    )
    if status_filter is not None:
        if status_filter not in {"pending_review", FAILURE_UPHELD, FAILURE_REOPENED}:
            raise _unprocessable("Unknown failure status filter.")
        query = query.where(DeliveryFailure.status == status_filter)
    rows = session.execute(
        query.order_by(DeliveryFailure.reported_at.desc(), DeliveryFailure.id)
    ).all()
    return [
        DeliveryFailureQueueItem(
            **_failure_response(failure).model_dump(),
            order_status=order.status,
        )
        for failure, order in rows
    ]


# --------------------------------------------------------------------------
# Out-of-address hand-over (A6)
# --------------------------------------------------------------------------


def _location_exception_response(
    row: DeliveryLocationException, *, replay: bool = False
) -> DeliveryLocationExceptionResponse:
    return DeliveryLocationExceptionResponse(
        id=row.id,
        order_id=row.order_id,
        courier_id=row.courier_id,
        reason=row.reason,
        note=row.note,
        distance_m=row.distance_m,
        proximity_state=row.proximity_state,
        created_at=row.created_at,
        idempotent_replay=replay,
    )


def record_location_exception(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    *,
    reason: str,
    note: str | None,
    idempotency_key: str | None,
) -> DeliveryLocationExceptionResponse:
    """Record the courier's stated out-of-address hand-over.

    Never blocks or authorizes the delivery by itself: the server has no approved
    radius, so it stores the measured distance and the *available* verdict
    (``unknown`` when no tolerance is configured) and lets administration review
    it. The distance is always server-measured.
    """
    tracking._require_tracking_mode(session)
    order = tracking._order_for_update(session, order_id)
    tracking._live_rejects_test_order(order)
    delivery = tracking._delivery_for_update(session, order_id)
    tracking._require_assigned_courier(delivery, actor)
    if delivery.state not in {"assigned", "picked_up"}:
        raise _conflict(
            "Location exceptions are accepted only for an active delivery.",
            code="delivery_not_active",
        )
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise _unprocessable(
            "A reason is required to record an out-of-address hand-over.",
            code="location_exception_reason_required",
        )
    key = idempotency.normalize_key(idempotency_key)
    if key is None:
        raise _unprocessable(
            "An Idempotency-Key header is required for this endpoint.",
            code=idempotency.REASON_KEY_INVALID,
        )
    clean_note = (note or "").strip() or None
    acquire_transaction_locks(
        session, [f"delivery:location_exception:{actor.id}:{key}"]
    )
    existing = session.scalar(
        select(DeliveryLocationException).where(
            DeliveryLocationException.courier_id == actor.id,
            DeliveryLocationException.idempotency_key == key,
        )
    )
    if existing is not None:
        if (
            existing.order_id != order.id
            or existing.reason != clean_reason
            or existing.note != clean_note
        ):
            raise _conflict(
                "This Idempotency-Key was already used for a different request.",
                code=idempotency.REASON_KEY_REUSED,
            )
        return _location_exception_response(existing, replay=True)

    verdict = proximity(order, delivery)
    row = DeliveryLocationException(
        order_id=order.id,
        courier_id=actor.id,
        reason=clean_reason,
        note=clean_note,
        distance_m=verdict["distance_m"],
        proximity_state=verdict["state"],
        recorded_latitude=delivery.last_latitude,
        recorded_longitude=delivery.last_longitude,
        idempotency_key=key,
        created_at=_now(),
    )
    session.add(row)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        existing = session.scalar(
            select(DeliveryLocationException).where(
                DeliveryLocationException.courier_id == actor.id,
                DeliveryLocationException.idempotency_key == key,
            )
        )
        if existing is None:  # pragma: no cover
            raise
        return _location_exception_response(existing, replay=True)
    tracking._event(
        session,
        order,
        actor,
        "courier",
        "delivery_location_exception",
        order.status,
        order.status,
        reason=f"proximity:{verdict['state']}",
    )
    _audit(
        session,
        actor,
        "delivery.location_exception_recorded",
        "delivery_location_exception",
        str(row.id),
        detail={
            "order_id": str(order.id),
            "courier_id": str(actor.id),
            "proximity_state": verdict["state"],
            "distance_m": verdict["distance_m"],
            "tolerance_configured": verdict["tolerance_m"] is not None,
        },
    )
    session.flush()
    return _location_exception_response(row)


def list_location_exceptions(
    session: Session, admin: User, *, limit: int = 100
) -> list[DeliveryLocationExceptionResponse]:
    if not tracking._is_admin(admin):
        raise tracking._forbidden(
            "Out-of-address exceptions are visible to administration."
        )
    rows = session.scalars(
        select(DeliveryLocationException)
        .order_by(DeliveryLocationException.created_at.desc())
        .limit(max(1, min(limit, 200)))
    ).all()
    return [_location_exception_response(row) for row in rows]


# --------------------------------------------------------------------------
# GPS exceptions (A7)
# --------------------------------------------------------------------------


def _require_gps_exception_authorization(session: Session, admin: User) -> None:
    """Administrator role plus an explicit owner designation.

    No row is seeded, so a fresh deployment cannot approve a GPS exception until
    the owner designates an administrator. A second administrator is always
    required: an actor cannot designate themselves.
    """
    if not tracking._is_admin(admin):
        raise tracking._forbidden(
            "GPS exceptions require a SOFRA administrator."
        )
    designated = session.scalar(
        select(DeliveryGpsExceptionAuthorization.user_id).where(
            DeliveryGpsExceptionAuthorization.user_id == admin.id
        )
    )
    if designated is None:
        raise tracking._forbidden(
            "This administrator is not authorized to decide GPS exceptions."
        )


def grant_gps_exception_authority(
    session: Session,
    admin: User,
    *,
    target_user_id: uuid.UUID,
    reason: str,
) -> dict:
    """Designate an administrator to decide GPS exceptions."""
    if not tracking._is_admin(admin):
        raise tracking._forbidden(
            "GPS exception designation requires a SOFRA administrator."
        )
    if target_user_id == admin.id:
        raise tracking._forbidden(
            "An administrator cannot designate themselves for GPS exceptions."
        )
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise _unprocessable("A designation reason is required.")
    target = session.scalar(select(User).where(User.id == target_user_id))
    if target is None or not tracking._is_admin(target):
        raise _unprocessable("The designated user must be a SOFRA administrator.")
    existing = session.scalar(
        select(DeliveryGpsExceptionAuthorization).where(
            DeliveryGpsExceptionAuthorization.user_id == target_user_id
        )
    )
    if existing is not None:
        return {
            "user_id": existing.user_id,
            "reason": existing.reason,
            "created_at": existing.created_at,
            "idempotent_replay": True,
        }
    row = DeliveryGpsExceptionAuthorization(
        user_id=target_user_id,
        created_by_user_id=admin.id,
        reason=clean_reason,
        created_at=_now(),
    )
    session.add(row)
    session.flush()
    _audit(
        session,
        admin,
        "delivery.gps_exception_authorized",
        "user",
        str(target_user_id),
        reason=clean_reason,
        detail={"granted_by": str(admin.id)},
    )
    return {
        "user_id": row.user_id,
        "reason": row.reason,
        "created_at": row.created_at,
        "idempotent_replay": False,
    }


def revoke_gps_exception_authority(
    session: Session, admin: User, target_user_id: uuid.UUID
) -> None:
    """Remove a designation. Existing decisions are never rewritten."""
    if not tracking._is_admin(admin):
        raise tracking._forbidden(
            "GPS exception designation requires a SOFRA administrator."
        )
    row = session.scalar(
        select(DeliveryGpsExceptionAuthorization).where(
            DeliveryGpsExceptionAuthorization.user_id == target_user_id
        )
    )
    if row is None:
        return
    reason = row.reason
    session.delete(row)
    session.flush()
    _audit(
        session,
        admin,
        "delivery.gps_exception_authorization_revoked",
        "user",
        str(target_user_id),
        reason=reason,
        detail={"revoked_by": str(admin.id)},
    )


def _gps_exception_response(
    row: DeliveryGpsException, *, replay: bool = False
) -> DeliveryGpsExceptionResponse:
    return DeliveryGpsExceptionResponse(
        id=row.id,
        order_id=row.order_id,
        courier_id=row.courier_id,
        status=row.status,
        reason=row.reason,
        requested_at=row.requested_at,
        decided_at=row.decided_at,
        decided_by_user_id=row.decided_by_user_id,
        decision_note=row.decision_note,
        idempotent_replay=replay,
    )


def request_gps_exception(
    session: Session,
    actor: User,
    order_id: uuid.UUID,
    *,
    reason: str,
    idempotency_key: str | None = None,
) -> DeliveryGpsExceptionResponse:
    """The assigned courier asks for administrative relief from the stop gate.

    The courier can never approve this themselves, and the request records no
    position: it is a request for a permission, not evidence.
    """
    tracking._require_tracking_mode(session)
    if not tracking._is_courier(actor):
        raise tracking._forbidden("A courier account is required.")
    order = tracking._order_for_update(session, order_id)
    tracking._live_rejects_test_order(order)
    delivery = tracking._delivery_for_update(session, order_id)
    tracking._require_assigned_courier(delivery, actor)
    if delivery.state not in {"assigned", "picked_up"}:
        raise _conflict(
            "A GPS exception can be requested only for an active delivery.",
            code="delivery_not_active",
        )
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise _unprocessable(
            "A reason is required to request a GPS exception.",
            code="gps_exception_reason_required",
        )
    idempotency.normalize_key(idempotency_key)
    acquire_transaction_locks(session, [f"delivery:gps_exception:{order.id}"])
    existing = session.scalar(
        select(DeliveryGpsException)
        .where(
            DeliveryGpsException.order_id == order.id,
            DeliveryGpsException.status.in_(
                (GPS_EXCEPTION_PENDING, GPS_EXCEPTION_APPROVED)
            ),
        )
        .with_for_update()
    )
    if existing is not None:
        # Pending or already approved: the request is answered, not duplicated.
        return _gps_exception_response(existing, replay=True)
    row = DeliveryGpsException(
        order_id=order.id,
        courier_id=actor.id,
        reason=clean_reason,
        status=GPS_EXCEPTION_PENDING,
        requested_at=_now(),
    )
    session.add(row)
    try:
        with session.begin_nested():
            session.flush()
    except IntegrityError:
        existing = session.scalar(
            select(DeliveryGpsException).where(
                DeliveryGpsException.order_id == order.id,
                DeliveryGpsException.status.in_(
                    (GPS_EXCEPTION_PENDING, GPS_EXCEPTION_APPROVED)
                ),
            )
        )
        if existing is None:  # pragma: no cover
            raise
        return _gps_exception_response(existing, replay=True)
    tracking._event(
        session,
        order,
        actor,
        "courier",
        "delivery_gps_exception_requested",
        order.status,
        order.status,
        reason="gps_exception_requested",
    )
    _audit(
        session,
        actor,
        "delivery.gps_exception_requested",
        "delivery_gps_exception",
        str(row.id),
        detail={"order_id": str(order.id), "courier_id": str(actor.id)},
    )
    session.flush()
    return _gps_exception_response(row)


def decide_gps_exception(
    session: Session,
    admin: User,
    exception_id: uuid.UUID,
    *,
    decision: str,
    note: str | None,
) -> DeliveryGpsExceptionResponse:
    """Approve or reject one GPS exception. Never records location evidence."""
    _require_gps_exception_authorization(session, admin)
    if decision not in {GPS_EXCEPTION_APPROVED, GPS_EXCEPTION_REJECTED}:
        raise _unprocessable("decision must be 'approved' or 'rejected'.")
    clean_note = (note or "").strip() or None
    if decision == GPS_EXCEPTION_REJECTED and clean_note is None:
        raise _unprocessable(
            "A rejection reason is required.", code="gps_exception_note_required"
        )
    row = session.scalar(
        select(DeliveryGpsException)
        .where(DeliveryGpsException.id == exception_id)
        .with_for_update()
    )
    if row is None:
        raise _not_found("GPS exception not found.")
    if row.status != GPS_EXCEPTION_PENDING:
        if row.status == decision:
            return _gps_exception_response(row, replay=True)
        raise _conflict("This GPS exception already has a different decision.")

    order = tracking._order_for_update(session, row.order_id)
    row.status = decision
    row.decided_by_user_id = admin.id
    row.decided_at = _now()
    row.decision_note = clean_note
    tracking._event(
        session,
        order,
        admin,
        "admin",
        "delivery_gps_exception_decided",
        order.status,
        order.status,
        reason=f"gps_exception_{decision}",
    )
    _audit(
        session,
        admin,
        "delivery.gps_exception_decided",
        "delivery_gps_exception",
        str(row.id),
        reason=clean_note,
        detail={
            "order_id": str(order.id),
            "decision": decision,
            "courier_id": str(row.courier_id),
            "decision_is_permission_only": "true",
        },
    )
    session.flush()
    return _gps_exception_response(row)


def list_gps_exceptions(
    session: Session, admin: User, *, status_filter: str | None = None, limit: int = 100
) -> list[DeliveryGpsExceptionResponse]:
    if not tracking._is_admin(admin):
        raise tracking._forbidden("GPS exceptions are visible to administration.")
    query = select(DeliveryGpsException)
    if status_filter is not None:
        if status_filter not in {
            GPS_EXCEPTION_PENDING,
            GPS_EXCEPTION_APPROVED,
            GPS_EXCEPTION_REJECTED,
        }:
            raise _unprocessable("Unknown GPS exception status filter.")
        query = query.where(DeliveryGpsException.status == status_filter)
    rows = session.scalars(
        query.order_by(DeliveryGpsException.requested_at.desc()).limit(
            max(1, min(limit, 200))
        )
    ).all()
    return [_gps_exception_response(row) for row in rows]


def approved_gps_exception(
    session: Session, order_id: uuid.UUID
) -> DeliveryGpsException | None:
    """The approved relief for an order, if any. Permission — not evidence."""
    return session.scalar(
        select(DeliveryGpsException)
        .where(
            DeliveryGpsException.order_id == order_id,
            DeliveryGpsException.status == GPS_EXCEPTION_APPROVED,
        )
        .order_by(DeliveryGpsException.decided_at.desc())
    )


def latest_failure(session: Session, order_id: uuid.UUID) -> DeliveryFailure | None:
    return session.scalar(
        select(DeliveryFailure).where(DeliveryFailure.order_id == order_id)
    )


def latest_location_exception(
    session: Session, order_id: uuid.UUID
) -> DeliveryLocationException | None:
    return session.scalar(
        select(DeliveryLocationException)
        .where(DeliveryLocationException.order_id == order_id)
        .order_by(DeliveryLocationException.created_at.desc())
    )


__all__ = [
    "FAILURE_REOPENED",
    "FAILURE_UPHELD",
    "GPS_EXCEPTION_APPROVED",
    "GPS_EXCEPTION_PENDING",
    "GPS_EXCEPTION_REJECTED",
    "PROXIMITY_OUTSIDE",
    "PROXIMITY_UNKNOWN",
    "PROXIMITY_WITHIN",
    "approved_gps_exception",
    "decide_gps_exception",
    "fail_delivery",
    "grant_gps_exception_authority",
    "latest_failure",
    "latest_location_exception",
    "list_failures",
    "list_gps_exceptions",
    "list_location_exceptions",
    "proximity",
    "record_location_exception",
    "request_gps_exception",
    "review_failure",
    "revoke_gps_exception_authority",
]
