"""Courier delivery assignment and GPS tracking.

Additive migration:

* ``order_deliveries`` ï؟½?? one courier assignment per order, delivery stage,
  last known fix and cumulative tracked distance;
* ``order_location_pings`` ï؟½?? append-only GPS breadcrumbs with per-segment and
  cumulative distance computed by PostGIS ``ST_DistanceSphere`` at write time;
* extends the ``order_events`` actor/event check constraints so courier
  assignment, pickup, location reports and delivery completion are auditable.

No data is seeded. Downgrade removes only the two new tables and restores the
previous ``order_events`` constraints.

Revision ID: f20261123cour
Revises: e20261121fin
"""

from __future__ import annotations

import os

import sqlalchemy as sa
from alembic import op

revision = "f20261123cour"
down_revision = "e20261121fin"
branch_labels = None
depends_on = None

_ACTOR_TYPES_V2 = "actor_type IN ('customer', 'store', 'admin', 'courier')"
_EVENT_TYPES_V2 = (
    "event_type IN ('status_transition', 'cancellation_requested', "
    "'cancellation_decision', 'courier_assigned', 'courier_picked_up', "
    "'courier_location', 'delivery_completed')"
)
_ACTOR_TYPES_V1 = "actor_type IN ('customer', 'store', 'admin')"
_EVENT_TYPES_V1 = (
    "event_type IN ('status_transition', 'cancellation_requested', "
    "'cancellation_decision')"
)


_SCHEMA = os.getenv("SOFRA_DB_SCHEMA") or None

def _has_table(name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return insp.has_table(name, schema=_SCHEMA)


def _has_index(table: str, name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return any(ix.get("name") == name for ix in insp.get_indexes(table, schema=_SCHEMA))


def upgrade() -> None:
    if not _has_table("order_deliveries"):
        op.create_table(
            "order_deliveries",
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
            sa.Column(
                "assigned_by_user_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column(
                "state",
                sa.String(length=16),
                nullable=False,
                server_default="assigned",
            ),
            sa.Column(
                "assigned_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.Column("picked_up_at", sa.DateTime(timezone=True)),
            sa.Column("delivered_at", sa.DateTime(timezone=True)),
            sa.Column("cancelled_at", sa.DateTime(timezone=True)),
            sa.Column("last_latitude", sa.Numeric(10, 7)),
            sa.Column("last_longitude", sa.Numeric(10, 7)),
            sa.Column("last_location_at", sa.DateTime(timezone=True)),
            sa.Column(
                "cumulative_distance_m", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column("ping_count", sa.Integer(), nullable=False, server_default="0"),
            sa.UniqueConstraint("order_id", name="uq_order_deliveries_order"),
            sa.CheckConstraint(
                "state IN ('assigned', 'picked_up', 'delivered', 'cancelled')",
                name="ck_order_deliveries_state",
            ),
            sa.CheckConstraint(
                "last_latitude IS NULL OR (last_latitude BETWEEN -90 AND 90)",
                name="ck_order_deliveries_latitude",
            ),
            sa.CheckConstraint(
                "last_longitude IS NULL OR (last_longitude BETWEEN -180 AND 180)",
                name="ck_order_deliveries_longitude",
            ),
            sa.CheckConstraint(
                "cumulative_distance_m >= 0",
                name="ck_order_deliveries_distance_nonnegative",
            ),
        )
    if _has_table("order_deliveries"):
        if not _has_index("order_deliveries", "ix_order_deliveries_courier_assigned"):
            op.create_index(
                "ix_order_deliveries_courier_assigned",
                "order_deliveries",
                ["courier_id", "assigned_at"],
            )
        if not _has_index("order_deliveries", "ix_order_deliveries_state_assigned"):
            op.create_index(
                "ix_order_deliveries_state_assigned",
                "order_deliveries",
                ["state", "assigned_at"],
            )

    if not _has_table("order_location_pings"):
        op.create_table(
            "order_location_pings",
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
            sa.Column("latitude", sa.Numeric(10, 7), nullable=False),
            sa.Column("longitude", sa.Numeric(10, 7), nullable=False),
            sa.Column("accuracy_m", sa.Numeric(10, 2)),
            sa.Column(
                "segment_distance_m", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column(
                "cumulative_distance_m", sa.Integer(), nullable=False, server_default="0"
            ),
            sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column(
                "received_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.CheckConstraint(
                "latitude BETWEEN -90 AND 90", name="ck_order_location_pings_latitude"
            ),
            sa.CheckConstraint(
                "longitude BETWEEN -180 AND 180", name="ck_order_location_pings_longitude"
            ),
            sa.CheckConstraint(
                "accuracy_m IS NULL OR accuracy_m >= 0",
                name="ck_order_location_pings_accuracy",
            ),
            sa.CheckConstraint(
                "segment_distance_m >= 0 AND cumulative_distance_m >= 0",
                name="ck_order_location_pings_distances",
            ),
        )
    if _has_table("order_location_pings"):
        if not _has_index("order_location_pings", "ix_order_location_pings_order_recorded"):
            op.create_index(
                "ix_order_location_pings_order_recorded",
                "order_location_pings",
                ["order_id", "recorded_at"],
            )
        if not _has_index("order_location_pings", "ix_order_location_pings_courier_received"):
            op.create_index(
                "ix_order_location_pings_courier_received",
                "order_location_pings",
                ["courier_id", "received_at"],
            )

    # Extend order_events checks (guard against duplicate)
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_checks = {c.get('name') for c in insp.get_check_constraints('order_events', schema=_SCHEMA)}
    if 'ck_order_events_actor_type' in existing_checks:
        op.drop_constraint("ck_order_events_actor_type", "order_events", type_="check")
    if 'ck_order_events_event_type' in existing_checks:
        op.drop_constraint("ck_order_events_event_type", "order_events", type_="check")
    op.create_check_constraint(
        "ck_order_events_actor_type", "order_events", _ACTOR_TYPES_V2
    )
    op.create_check_constraint(
        "ck_order_events_event_type", "order_events", _EVENT_TYPES_V2
    )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    existing_checks = {c.get('name') for c in insp.get_check_constraints('order_events', schema=_SCHEMA)}
    if 'ck_order_events_event_type' in existing_checks:
        op.drop_constraint("ck_order_events_event_type", "order_events", type_="check")
    if 'ck_order_events_actor_type' in existing_checks:
        op.drop_constraint("ck_order_events_actor_type", "order_events", type_="check")
    op.create_check_constraint(
        "ck_order_events_actor_type", "order_events", _ACTOR_TYPES_V1
    )
    op.create_check_constraint(
        "ck_order_events_event_type", "order_events", _EVENT_TYPES_V1
    )
    if _has_table("order_location_pings"):
        if _has_index("order_location_pings", "ix_order_location_pings_courier_received"):
            op.drop_index("ix_order_location_pings_courier_received", table_name="order_location_pings")
        if _has_index("order_location_pings", "ix_order_location_pings_order_recorded"):
            op.drop_index("ix_order_location_pings_order_recorded", table_name="order_location_pings")
        op.drop_table("order_location_pings")
    if _has_table("order_deliveries"):
        if _has_index("order_deliveries", "ix_order_deliveries_state_assigned"):
            op.drop_index("ix_order_deliveries_state_assigned", table_name="order_deliveries")
        if _has_index("order_deliveries", "ix_order_deliveries_courier_assigned"):
            op.drop_index("ix_order_deliveries_courier_assigned", table_name="order_deliveries")
        op.drop_table("order_deliveries")

