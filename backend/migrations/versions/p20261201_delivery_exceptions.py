"""Delivery failure outcome, courier idempotency and administrative exceptions.

Additive migration for the SOFRA Driver closure (owner decisions A1, A2, A6, A7):

* ``orders.status`` and ``order_deliveries.state`` gain ``delivery_failed``;
* ``order_events.event_type`` gains the five exception events;
* ``delivery_idempotency_keys`` records one courier transition per
  (courier, operation, Idempotency-Key), enforced by a unique constraint;
* ``delivery_failures`` / ``delivery_failure_reviews`` record an independent
  "could not deliver" outcome, its five reasons and the single administrative
  decision (no money, COD or loyalty column is touched);
* ``delivery_location_exceptions`` records an out-of-address hand-over with a
  server-measured distance and an explicit ``unknown`` verdict when no approved
  tolerance is configured;
* ``delivery_gps_exceptions`` / ``delivery_gps_exception_authorizations`` hold
  the administrative bypass for a device that cannot prove a stop. No row is
  seeded anywhere: an exception cannot be approved until the owner designates an
  administrator.

No existing row is rewritten or deleted. The downgrade refuses to run while any
new table holds data, because dropping it would destroy the audit trail of what
a courier and an administrator actually did.

Revision ID: p20261201deliveryexc
Revises: o20261127loyaltyreviewreveal
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy import text

revision = "p20261201deliveryexc"
down_revision = "o20261127loyaltyreviewreveal"
branch_labels = None
depends_on = None

_ORDER_STATUS_V1 = (
    "status IN ('pending', 'accepted', 'preparing', 'ready', "
    "'out_for_delivery', 'delivered', 'rejected', 'cancelled')"
)
_ORDER_STATUS_V2 = (
    "status IN ('pending', 'accepted', 'preparing', 'ready', "
    "'out_for_delivery', 'delivered', 'delivery_failed', 'rejected', "
    "'cancelled')"
)
_DELIVERY_STATE_V1 = "state IN ('assigned', 'picked_up', 'delivered', 'cancelled')"
_DELIVERY_STATE_V2 = (
    "state IN ('assigned', 'picked_up', 'delivered', 'cancelled', "
    "'delivery_failed')"
)
_EVENT_TYPES_V3 = (
    "event_type IN ('status_transition', 'cancellation_requested', "
    "'cancellation_decision', 'courier_assigned', 'courier_accepted', "
    "'courier_picked_up', 'courier_location', 'delivery_completed')"
)
_EVENT_TYPES_V4 = (
    "event_type IN ('status_transition', 'cancellation_requested', "
    "'cancellation_decision', 'courier_assigned', 'courier_accepted', "
    "'courier_picked_up', 'courier_location', 'delivery_completed', "
    "'delivery_failed', 'delivery_failure_reviewed', "
    "'delivery_location_exception', 'delivery_gps_exception_requested', "
    "'delivery_gps_exception_decided')"
)

_NEW_TABLES = (
    "delivery_idempotency_keys",
    "delivery_location_exceptions",
    "delivery_failures",
    "delivery_failure_reviews",
    "delivery_gps_exceptions",
    "delivery_gps_exception_authorizations",
)


def upgrade() -> None:
    op.drop_constraint("ck_orders_status", "orders", type_="check")
    op.create_check_constraint("ck_orders_status", "orders", _ORDER_STATUS_V2)

    op.drop_constraint(
        "ck_order_deliveries_state", "order_deliveries", type_="check"
    )
    op.create_check_constraint(
        "ck_order_deliveries_state", "order_deliveries", _DELIVERY_STATE_V2
    )

    op.drop_constraint("ck_order_events_event_type", "order_events", type_="check")
    op.create_check_constraint(
        "ck_order_events_event_type", "order_events", _EVENT_TYPES_V4
    )

    op.create_table(
        "delivery_idempotency_keys",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "order_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "courier_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("operation", sa.String(length=24), nullable=False),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("order_status", sa.String(length=24), nullable=False),
        sa.Column("delivery_state", sa.String(length=24), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "courier_id",
            "operation",
            "idempotency_key",
            name="uq_delivery_idempotency_courier_operation_key",
        ),
        sa.CheckConstraint(
            "operation IN ('pickup', 'complete', 'delivery_failed')",
            name="ck_delivery_idempotency_operation",
        ),
        sa.CheckConstraint(
            "length(btrim(idempotency_key)) > 0",
            name="ck_delivery_idempotency_key_not_empty",
        ),
    )
    op.create_index(
        "ix_delivery_idempotency_order_operation",
        "delivery_idempotency_keys",
        ["order_id", "operation"],
    )

    op.create_table(
        "delivery_location_exceptions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "order_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "courier_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column("distance_m", sa.Integer()),
        sa.Column(
            "proximity_state",
            sa.String(length=12),
            nullable=False,
            server_default="unknown",
        ),
        sa.Column("recorded_latitude", sa.Numeric(10, 7)),
        sa.Column("recorded_longitude", sa.Numeric(10, 7)),
        sa.Column("recorded_accuracy_m", sa.Numeric(10, 2)),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_delivery_location_exceptions_reason",
        ),
        sa.CheckConstraint(
            "proximity_state IN ('within', 'outside', 'unknown')",
            name="ck_delivery_location_exceptions_proximity",
        ),
        sa.CheckConstraint(
            "distance_m IS NULL OR distance_m >= 0",
            name="ck_delivery_location_exceptions_distance",
        ),
        sa.UniqueConstraint(
            "courier_id",
            "idempotency_key",
            name="uq_delivery_location_exceptions_key",
        ),
    )
    op.create_index(
        "ix_delivery_location_exceptions_order",
        "delivery_location_exceptions",
        ["order_id", "created_at"],
    )

    op.create_table(
        "delivery_failures",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "order_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "courier_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("note", sa.Text()),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default="pending_review",
        ),
        sa.Column(
            "location_exception_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("delivery_location_exceptions.id", ondelete="RESTRICT"),
        ),
        sa.Column(
            "reported_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "reviewed_by_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("review_note", sa.Text()),
        sa.CheckConstraint(
            "reason IN ('customer_unreachable', 'customer_refused', "
            "'wrong_address', 'access_issue', 'other')",
            name="ck_delivery_failures_reason",
        ),
        sa.CheckConstraint(
            "reason <> 'other' OR (note IS NOT NULL AND length(btrim(note)) > 0)",
            name="ck_delivery_failures_other_requires_note",
        ),
        sa.CheckConstraint(
            "status IN ('pending_review', 'upheld', 'reopened')",
            name="ck_delivery_failures_status",
        ),
        sa.UniqueConstraint("order_id", name="uq_delivery_failures_order"),
    )
    op.create_index(
        "ix_delivery_failures_status_reported",
        "delivery_failures",
        ["status", "reported_at"],
    )

    op.create_table(
        "delivery_failure_reviews",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "failure_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("delivery_failures.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "order_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "actor_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "decision IN ('upheld', 'reopened')",
            name="ck_delivery_failure_reviews_decision",
        ),
        sa.CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_delivery_failure_reviews_reason",
        ),
        sa.UniqueConstraint(
            "failure_id", name="uq_delivery_failure_reviews_failure"
        ),
    )

    op.create_table(
        "delivery_gps_exceptions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "order_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "courier_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "status", sa.String(length=12), nullable=False, server_default="pending"
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "decided_by_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.Text()),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_delivery_gps_exceptions_status",
        ),
        sa.CheckConstraint(
            "length(btrim(reason)) > 0", name="ck_delivery_gps_exceptions_reason"
        ),
        sa.CheckConstraint(
            "decision_note IS NULL OR length(btrim(decision_note)) > 0",
            name="ck_delivery_gps_exceptions_decision_note",
        ),
        sa.CheckConstraint(
            "decided_at IS NULL OR decided_by_user_id IS NOT NULL",
            name="ck_delivery_gps_exceptions_decider",
        ),
    )
    op.create_index(
        "uq_delivery_gps_exceptions_open_order",
        "delivery_gps_exceptions",
        ["order_id"],
        unique=True,
        postgresql_where=text("status IN ('pending', 'approved')"),
    )
    op.create_index(
        "ix_delivery_gps_exceptions_status",
        "delivery_gps_exceptions",
        ["status", "requested_at"],
    )

    op.create_table(
        "delivery_gps_exception_authorizations",
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "created_by_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "length(btrim(reason)) > 0",
            name="ck_delivery_gps_exception_authorizations_reason",
        ),
    )


def _assert_new_tables_empty() -> None:
    """Refuse to destroy courier/administrator history on downgrade."""
    if context.is_offline_mode():
        raise RuntimeError(
            "Downgrade of the delivery exception tables requires an online "
            "connection so their contents can be checked."
        )
    connection = op.get_bind()
    for table in _NEW_TABLES:
        has_data = connection.scalar(
            sa.select(sa.literal(1))
            .select_from(sa.table(table, sa.column("id", sa.Uuid())))
            .limit(1)
        )
        if has_data:
            raise RuntimeError(
                f"Refusing to drop non-empty {table}; the delivery failure, "
                "idempotency and exception audit trail must be preserved."
            )


def downgrade() -> None:
    _assert_new_tables_empty()

    op.drop_table("delivery_gps_exception_authorizations")
    op.drop_index(
        "ix_delivery_gps_exceptions_status", table_name="delivery_gps_exceptions"
    )
    op.drop_index(
        "uq_delivery_gps_exceptions_open_order",
        table_name="delivery_gps_exceptions",
    )
    op.drop_table("delivery_gps_exceptions")
    op.drop_table("delivery_failure_reviews")
    op.drop_index(
        "ix_delivery_failures_status_reported", table_name="delivery_failures"
    )
    op.drop_table("delivery_failures")
    op.drop_index(
        "ix_delivery_location_exceptions_order",
        table_name="delivery_location_exceptions",
    )
    op.drop_table("delivery_location_exceptions")
    op.drop_index(
        "ix_delivery_idempotency_order_operation",
        table_name="delivery_idempotency_keys",
    )
    op.drop_table("delivery_idempotency_keys")

    op.drop_constraint("ck_order_events_event_type", "order_events", type_="check")
    op.create_check_constraint(
        "ck_order_events_event_type", "order_events", _EVENT_TYPES_V3
    )
    op.drop_constraint(
        "ck_order_deliveries_state", "order_deliveries", type_="check"
    )
    op.create_check_constraint(
        "ck_order_deliveries_state", "order_deliveries", _DELIVERY_STATE_V1
    )
    op.drop_constraint("ck_orders_status", "orders", type_="check")
    op.create_check_constraint("ck_orders_status", "orders", _ORDER_STATUS_V1)
