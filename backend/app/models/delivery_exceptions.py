"""Delivery exceptions and server-side idempotency for courier transitions.

Five concepts that the delivery stage needs and previously lacked:

* ``delivery_idempotency_keys`` - one row per (courier, operation, key) so a
  retried pickup/complete/failure cannot be applied twice. The key is enforced
  by a unique constraint, not by application state, so two workers racing the
  same retry end up with exactly one row and one transition.
* ``delivery_location_exceptions`` - the courier's statement that the hand-over
  happened somewhere other than the recorded address. The row records the
  measured distance and the proximity verdict that was available at the time;
  an unapproved tolerance is stored as ``unknown`` rather than invented.
* ``delivery_failures`` - an independent "could not deliver" outcome with one
  of five approved reasons, an operator review and an append-only decision.
* ``delivery_failure_reviews`` - the single administrative decision per failure.
* ``delivery_gps_exceptions`` / ``delivery_gps_exception_authorizations`` - the
  administrative bypass for a device that cannot produce a stop confirmation.
  The bypass is a *permission*, never evidence of the vehicle's position: no
  row is seeded, and only an explicitly designated administrator can decide one.

No money, COD, payment or loyalty column is written by any of these tables.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# Owner-approved failure reasons (decision A1). The list is closed: an unknown
# reason is a 422, never a free-text substitution.
FAILURE_REASONS = (
    "customer_unreachable",
    "customer_refused",
    "wrong_address",
    "access_issue",
    "other",
)
_FAILURE_REASONS_SQL = ", ".join(f"'{reason}'" for reason in FAILURE_REASONS)
_FAILURE_STATUSES = "'pending_review', 'upheld', 'reopened'"
_REVIEW_DECISIONS = "'upheld', 'reopened'"
_PROXIMITY_STATES = "'within', 'outside', 'unknown'"
_GPS_STATUSES = "'pending', 'approved', 'rejected'"


class DeliveryIdempotencyKey(Base):
    """A courier transition that may be replayed, keyed by the caller's key."""

    __tablename__ = "delivery_idempotency_keys"
    __table_args__ = (
        UniqueConstraint(
            "courier_id",
            "operation",
            "idempotency_key",
            name="uq_delivery_idempotency_courier_operation_key",
        ),
        CheckConstraint(
            "operation IN ('pickup', 'complete', 'delivery_failed')",
            name="ck_delivery_idempotency_operation",
        ),
        CheckConstraint(
            "length(btrim(idempotency_key)) > 0",
            name="ck_delivery_idempotency_key_not_empty",
        ),
        Index(
            "ix_delivery_idempotency_order_operation", "order_id", "operation"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    operation: Mapped[str] = mapped_column(String(24), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    # sha256 of the canonical request payload: the same key with a different
    # payload is refused instead of silently replaying the first answer.
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    # State observed when the first attempt committed, kept as an audit record
    # of what the replay answered.
    order_status: Mapped[str] = mapped_column(String(24), nullable=False)
    delivery_state: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DeliveryLocationException(Base):
    """A hand-over recorded away from the address the customer chose."""

    __tablename__ = "delivery_location_exceptions"
    __table_args__ = (
        CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_delivery_location_exceptions_reason",
        ),
        CheckConstraint(
            f"proximity_state IN ({_PROXIMITY_STATES})",
            name="ck_delivery_location_exceptions_proximity",
        ),
        CheckConstraint(
            "distance_m IS NULL OR distance_m >= 0",
            name="ck_delivery_location_exceptions_distance",
        ),
        UniqueConstraint(
            "courier_id",
            "idempotency_key",
            name="uq_delivery_location_exceptions_key",
        ),
        Index(
            "ix_delivery_location_exceptions_order",
            "order_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    # Server-measured great-circle distance from the last accepted courier fix
    # to the customer's address. NULL when one of the two points is unknown; the
    # client never supplies a distance.
    distance_m: Mapped[int | None] = mapped_column(Integer)
    # The verdict available at recording time. ``unknown`` means no approved
    # tolerance exists (or a point is missing), not "inside the radius".
    proximity_state: Mapped[str] = mapped_column(
        String(12), default="unknown", server_default="unknown", nullable=False
    )
    recorded_latitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    recorded_longitude: Mapped[Decimal | None] = mapped_column(Numeric(10, 7))
    recorded_accuracy_m: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    idempotency_key: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DeliveryFailure(Base):
    """An explicit "could not deliver" outcome awaiting administrative review."""

    __tablename__ = "delivery_failures"
    __table_args__ = (
        CheckConstraint(
            f"reason IN ({_FAILURE_REASONS_SQL})",
            name="ck_delivery_failures_reason",
        ),
        # "other" is the only reason that must carry the courier's own words.
        CheckConstraint(
            "reason <> 'other' OR (note IS NOT NULL AND length(btrim(note)) > 0)",
            name="ck_delivery_failures_other_requires_note",
        ),
        CheckConstraint(
            f"status IN ({_FAILURE_STATUSES})",
            name="ck_delivery_failures_status",
        ),
        UniqueConstraint("order_id", name="uq_delivery_failures_order"),
        Index("ix_delivery_failures_status_reported", "status", "reported_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(16),
        default="pending_review",
        server_default="pending_review",
        nullable=False,
    )
    location_exception_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("delivery_location_exceptions.id", ondelete="RESTRICT")
    )
    reported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)


class DeliveryFailureReview(Base):
    """The single, immutable administrative decision for a delivery failure."""

    __tablename__ = "delivery_failure_reviews"
    __table_args__ = (
        CheckConstraint(
            f"decision IN ({_REVIEW_DECISIONS})",
            name="ck_delivery_failure_reviews_decision",
        ),
        CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_delivery_failure_reviews_reason",
        ),
        UniqueConstraint("failure_id", name="uq_delivery_failure_reviews_failure"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    failure_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("delivery_failures.id", ondelete="RESTRICT"), nullable=False
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DeliveryGpsException(Base):
    """An administrative bypass for a device that cannot prove a stop.

    The row is a permission trail, never location evidence: it records who asked,
    why, who decided, and when. ``approved`` allows the courier's client to offer
    a final action without local stop evidence; it asserts nothing about where
    the vehicle is.
    """

    __tablename__ = "delivery_gps_exceptions"
    __table_args__ = (
        CheckConstraint(
            f"status IN ({_GPS_STATUSES})", name="ck_delivery_gps_exceptions_status"
        ),
        CheckConstraint(
            "length(btrim(reason)) > 0", name="ck_delivery_gps_exceptions_reason"
        ),
        CheckConstraint(
            "decision_note IS NULL OR length(btrim(decision_note)) > 0",
            name="ck_delivery_gps_exceptions_decision_note",
        ),
        CheckConstraint(
            "decided_at IS NULL OR decided_by_user_id IS NOT NULL",
            name="ck_delivery_gps_exceptions_decider",
        ),
        # One live (pending or approved) exception per order; a rejected one may
        # be followed by a new request.
        Index(
            "uq_delivery_gps_exceptions_open_order",
            "order_id",
            unique=True,
            postgresql_where=text("status IN ('pending', 'approved')"),
            sqlite_where=text("status IN ('pending', 'approved')"),
        ),
        Index("ix_delivery_gps_exceptions_status", "status", "requested_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    order_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), nullable=False
    )
    courier_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(12), default="pending", server_default="pending", nullable=False
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)


class DeliveryGpsExceptionAuthorization(Base):
    """Owner-designated administrator allowed to decide GPS exceptions.

    No rows are seeded by the migration. The actor must still be a global
    ``admin`` with a verified administrative session; the designation is the
    additional, explicit authority this decision requires.
    """

    __tablename__ = "delivery_gps_exception_authorizations"
    __table_args__ = (
        CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_delivery_gps_exception_authorizations_reason",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


__all__ = [
    "FAILURE_REASONS",
    "DeliveryFailure",
    "DeliveryFailureReview",
    "DeliveryGpsException",
    "DeliveryGpsExceptionAuthorization",
    "DeliveryIdempotencyKey",
    "DeliveryLocationException",
]
