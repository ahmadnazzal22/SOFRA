"""Courier delivery exceptions and their administrative review.

Route map (all under the delivery-tracking gate):

* ``POST /orders/{id}/delivery/failed`` — courier reports "could not deliver"
  with one of five approved reasons (``other`` needs a note). Accepts an
  ``Idempotency-Key`` header.
* ``POST /orders/{id}/delivery/failed/review`` — administrator decision
  (``upheld`` or ``reopened``); immutable, audited, no financial movement.
* ``GET  /delivery/failures`` — administrative review queue.
* ``POST /orders/{id}/delivery/location-exception`` — record an out-of-address
  hand-over (server-measured distance, never a client distance).
* ``GET  /delivery/location-exceptions`` — administrative view.
* ``POST /orders/{id}/delivery/gps-exception`` — courier requests relief from
  the client stop gate; the courier can never approve it.
* ``POST /delivery/gps-exceptions/{id}/decision`` — designated administrator
  approves or rejects it.
* ``GET  /delivery/gps-exceptions`` — administrative queue.
* ``POST/DELETE /admin/delivery-gps-exception-authorizations`` — designate or
  remove the administrator allowed to decide, with a mandatory reason.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_current_user, get_db
from app.models.identity import User
from app.schemas.delivery_exceptions import (
    DeliveryFailureQueueItem,
    DeliveryFailureRequest,
    DeliveryFailureResponse,
    DeliveryFailureReviewRequest,
    DeliveryGpsExceptionAuthorizationRequest,
    DeliveryGpsExceptionDecisionRequest,
    DeliveryGpsExceptionRequest,
    DeliveryGpsExceptionResponse,
    DeliveryLocationExceptionRequest,
    DeliveryLocationExceptionResponse,
)
from app.schemas.delivery_tracking import DeliveryTrackingResponse
from app.services import delivery_exceptions as exceptions

router = APIRouter(tags=["delivery exceptions"])
admin_router = APIRouter(tags=["delivery exceptions admin"])


def _idempotency_key_header(
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> str | None:
    return idempotency_key


@router.post(
    "/orders/{order_id}/delivery/failed",
    response_model=DeliveryTrackingResponse,
)
def post_delivery_failed(
    order_id: uuid.UUID,
    body: DeliveryFailureRequest,
    idempotency_key: str | None = Depends(_idempotency_key_header),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryTrackingResponse:
    return exceptions.fail_delivery(
        session,
        user,
        order_id,
        reason=body.reason,
        note=body.note,
        idempotency_key=idempotency_key,
        location_exception_id=body.location_exception_id,
    )


@router.post(
    "/orders/{order_id}/delivery/location-exception",
    response_model=DeliveryLocationExceptionResponse,
    status_code=201,
)
def post_location_exception(
    order_id: uuid.UUID,
    body: DeliveryLocationExceptionRequest,
    idempotency_key: str | None = Depends(_idempotency_key_header),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryLocationExceptionResponse:
    return exceptions.record_location_exception(
        session,
        user,
        order_id,
        reason=body.reason,
        note=body.note,
        idempotency_key=idempotency_key,
    )


@router.post(
    "/orders/{order_id}/delivery/gps-exception",
    response_model=DeliveryGpsExceptionResponse,
    status_code=201,
)
def post_gps_exception(
    order_id: uuid.UUID,
    body: DeliveryGpsExceptionRequest,
    idempotency_key: str | None = Depends(_idempotency_key_header),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> DeliveryGpsExceptionResponse:
    return exceptions.request_gps_exception(
        session,
        user,
        order_id,
        reason=body.reason,
        idempotency_key=idempotency_key,
    )


@admin_router.get(
    "/delivery/failures",
    response_model=list[DeliveryFailureQueueItem],
)
def get_failure_queue(
    status_filter: str | None = Query(default=None, alias="status"),
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[DeliveryFailureQueueItem]:
    return exceptions.list_failures(session, admin, status_filter=status_filter)


@admin_router.post(
    "/orders/{order_id}/delivery/failed/review",
    response_model=DeliveryFailureResponse,
)
def post_failure_review(
    order_id: uuid.UUID,
    body: DeliveryFailureReviewRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> DeliveryFailureResponse:
    return exceptions.review_failure(
        session, admin, order_id, decision=body.decision, reason=body.reason
    )


@admin_router.get(
    "/delivery/location-exceptions",
    response_model=list[DeliveryLocationExceptionResponse],
)
def get_location_exceptions(
    limit: int = Query(default=100, ge=1, le=200),
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[DeliveryLocationExceptionResponse]:
    return exceptions.list_location_exceptions(session, admin, limit=limit)


@admin_router.get(
    "/delivery/gps-exceptions",
    response_model=list[DeliveryGpsExceptionResponse],
)
def get_gps_exceptions(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=200),
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[DeliveryGpsExceptionResponse]:
    return exceptions.list_gps_exceptions(
        session, admin, status_filter=status_filter, limit=limit
    )


@admin_router.post(
    "/delivery/gps-exceptions/{exception_id}/decision",
    response_model=DeliveryGpsExceptionResponse,
)
def post_gps_exception_decision(
    exception_id: uuid.UUID,
    body: DeliveryGpsExceptionDecisionRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> DeliveryGpsExceptionResponse:
    return exceptions.decide_gps_exception(
        session, admin, exception_id, decision=body.decision, note=body.note
    )


@admin_router.post(
    "/admin/delivery-gps-exception-authorizations",
    status_code=201,
)
def post_gps_exception_authorization(
    body: DeliveryGpsExceptionAuthorizationRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict:
    return exceptions.grant_gps_exception_authority(
        session, admin, target_user_id=body.user_id, reason=body.reason
    )


@admin_router.delete(
    "/admin/delivery-gps-exception-authorizations/{user_id}",
    status_code=204,
)
def delete_gps_exception_authorization(
    user_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> None:
    exceptions.revoke_gps_exception_authority(session, admin, user_id)


__all__ = ["admin_router", "router"]
