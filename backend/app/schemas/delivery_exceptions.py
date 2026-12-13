"""Request and response bodies for delivery exceptions and their reviews."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.models.delivery_exceptions import FAILURE_REASONS

FailureReason = Literal[
    "customer_unreachable",
    "customer_refused",
    "wrong_address",
    "access_issue",
    "other",
]
ProximityState = Literal["within", "outside", "unknown"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DeliveryFailureRequest(_Request):
    reason: FailureReason
    # Mandatory when reason is "other"; the server also enforces this in the
    # database check constraint.
    note: str | None = Field(default=None, max_length=1000)
    # Links an already recorded out-of-address exception to this failure.
    location_exception_id: uuid.UUID | None = None


class DeliveryFailureReviewRequest(_Request):
    decision: Literal["upheld", "reopened"]
    reason: str = Field(min_length=1, max_length=1000)


class DeliveryLocationExceptionRequest(_Request):
    reason: str = Field(min_length=1, max_length=500)
    note: str | None = Field(default=None, max_length=1000)


class DeliveryGpsExceptionRequest(_Request):
    reason: str = Field(min_length=1, max_length=500)


class DeliveryGpsExceptionDecisionRequest(_Request):
    decision: Literal["approved", "rejected"]
    note: str | None = Field(default=None, max_length=1000)


class DeliveryGpsExceptionAuthorizationRequest(_Request):
    user_id: uuid.UUID
    reason: str = Field(min_length=1, max_length=500)


class DeliveryFailureSummary(BaseModel):
    reason: str
    note: str | None = None
    status: str
    reported_at: datetime
    reviewed_at: datetime | None = None
    review_note: str | None = None


class DeliveryProximitySummary(BaseModel):
    """Server-measured hand-over distance and the verdict it supports.

    ``unknown`` is a real answer: no approved tolerance is configured, or one of
    the two points is missing. It is never reported as ``within``.
    """

    state: ProximityState
    distance_m: int | None = None
    tolerance_m: int | None = None


class DeliveryLocationExceptionSummary(BaseModel):
    id: uuid.UUID
    reason: str
    note: str | None = None
    distance_m: int | None = None
    proximity_state: str
    created_at: datetime


class DeliveryGpsExceptionSummary(BaseModel):
    id: uuid.UUID
    status: str
    reason: str
    requested_at: datetime
    decided_at: datetime | None = None


class DeliveryLocationExceptionResponse(DeliveryLocationExceptionSummary):
    order_id: uuid.UUID
    courier_id: uuid.UUID
    idempotent_replay: bool = False


class DeliveryGpsExceptionResponse(DeliveryGpsExceptionSummary):
    order_id: uuid.UUID
    courier_id: uuid.UUID
    decided_by_user_id: uuid.UUID | None = None
    decision_note: str | None = None
    idempotent_replay: bool = False


class DeliveryFailureResponse(BaseModel):
    order_id: uuid.UUID
    courier_id: uuid.UUID
    reason: str
    note: str | None = None
    status: str
    reported_at: datetime
    reviewed_by_user_id: uuid.UUID | None = None
    reviewed_at: datetime | None = None
    review_note: str | None = None
    location_exception_id: uuid.UUID | None = None
    idempotent_replay: bool = False


class DeliveryFailureQueueItem(DeliveryFailureResponse):
    """One row of the administrative review queue (no customer PII)."""

    order_status: str


ALLOWED_FAILURE_REASONS: tuple[str, ...] = FAILURE_REASONS


__all__ = [
    "ALLOWED_FAILURE_REASONS",
    "DeliveryFailureQueueItem",
    "DeliveryFailureRequest",
    "DeliveryFailureResponse",
    "DeliveryFailureReviewRequest",
    "DeliveryFailureSummary",
    "DeliveryGpsExceptionAuthorizationRequest",
    "DeliveryGpsExceptionDecisionRequest",
    "DeliveryGpsExceptionRequest",
    "DeliveryGpsExceptionResponse",
    "DeliveryGpsExceptionSummary",
    "DeliveryLocationExceptionRequest",
    "DeliveryLocationExceptionResponse",
    "DeliveryLocationExceptionSummary",
    "DeliveryProximitySummary",
]
