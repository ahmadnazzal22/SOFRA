"""Core ordering: real orders, payment attempts, couriers and deliveries.

Revision ID: d20261118ordering
Revises: d20261117merge

Additive and reversible. The only relaxation is ``ck_orders_test_only``: the
phase-one order API was restricted to fixture data, which made a real customer
checkout impossible. Orders are now validated against the live branch/store
state instead, while fixture branches keep their existing stricter checks.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d20261118ordering"
down_revision = "d20261117merge"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_orders_test_only", "orders", type_="check")
    op.add_column(
        "orders",
        sa.Column(
            "payment_method",
            sa.String(length=16),
            server_default="cash_on_delivery",
            nullable=False,
        ),
    )
    op.add_column(
        "orders", sa.Column("customer_phone_e164", sa.String(length=20))
    )
    op.add_column("orders", sa.Column("customer_note", sa.Text()))
    op.create_check_constraint(
        "ck_orders_payment_method",
        "orders",
        "payment_method IN ('cash_on_delivery', 'card')",
    )

    op.alter_column(
        "order_events", "actor_user_id", existing_type=sa.Uuid(), nullable=True
    )
    op.drop_constraint(
        "ck_order_events_actor_type", "order_events", type_="check"
    )
    op.drop_constraint(
        "ck_order_events_event_type", "order_events", type_="check"
    )
    op.add_column(
        "order_events",
        sa.Column("event_metadata", postgresql.JSONB(astext_type=sa.Text())),
    )
    op.create_check_constraint(
        "ck_order_events_actor_type",
        "order_events",
        "actor_type IN ('customer', 'store', 'courier', 'admin', 'system')",
    )
    op.create_check_constraint(
        "ck_order_events_event_type",
        "order_events",
        "event_type IN ('status_transition', 'cancellation_requested', "
        "'cancellation_decision', 'payment_status_transition', "
        "'delivery_status_transition', 'courier_assigned')",
    )

    op.create_table(
        "order_payments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column(
            "provider",
            sa.String(length=16),
            server_default="paytabs",
            nullable=False,
        ),
        sa.Column("provider_reference", sa.String(length=64)),
        sa.Column("cart_reference", sa.String(length=128), nullable=False),
        sa.Column("amount", sa.Numeric(precision=10, scale=3), nullable=False),
        sa.Column(
            "currency",
            sa.String(length=3),
            server_default="JOD",
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="created",
            nullable=False,
        ),
        sa.Column("checkout_url", sa.Text()),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("failure_reason", sa.Text()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('created', 'pending', 'paid', 'failed', 'expired', "
            "'cancelled', 'unknown')",
            name="ck_order_payments_status",
        ),
        sa.CheckConstraint(
            "amount > 0", name="ck_order_payments_amount_positive"
        ),
        sa.CheckConstraint("currency = 'JOD'", name="ck_order_payments_currency"),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("provider_reference"),
        sa.UniqueConstraint(
            "order_id",
            "idempotency_key",
            name="uq_order_payments_order_idempotency_key",
        ),
    )
    op.create_index(
        "ix_order_payments_order_created",
        "order_payments",
        ["order_id", "created_at"],
    )
    op.create_index(
        "ix_order_payments_status_created",
        "order_payments",
        ["status", "created_at"],
    )

    op.create_table(
        "couriers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column("phone_e164", sa.String(length=20)),
        sa.Column(
            "is_active", sa.Boolean(), server_default="true", nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["store_id"], ["stores.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "store_id", "user_id", name="uq_couriers_store_user"
        ),
    )
    op.create_index(
        "ix_couriers_store_active", "couriers", ["store_id", "is_active"]
    )

    op.create_table(
        "deliveries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("courier_id", sa.Uuid()),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="awaiting_courier",
            nullable=False,
        ),
        sa.Column(
            "version", sa.Integer(), server_default="1", nullable=False
        ),
        sa.Column("assigned_at", sa.DateTime(timezone=True)),
        sa.Column("picked_up_at", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("failed_at", sa.DateTime(timezone=True)),
        sa.Column("failure_reason", sa.Text()),
        sa.Column("current_latitude", sa.Numeric(precision=10, scale=7)),
        sa.Column("current_longitude", sa.Numeric(precision=10, scale=7)),
        sa.Column("current_accuracy_m", sa.Numeric(precision=8, scale=2)),
        sa.Column("location_updated_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('awaiting_courier', 'assigned', "
            "'heading_to_restaurant', 'picked_up', 'heading_to_customer', "
            "'delivered', 'failed', 'cancelled')",
            name="ck_deliveries_status",
        ),
        sa.CheckConstraint("version >= 1", name="ck_deliveries_version_positive"),
        sa.CheckConstraint(
            "(current_latitude IS NULL AND current_longitude IS NULL) OR "
            "(current_latitude BETWEEN -90 AND 90 AND current_longitude "
            "BETWEEN -180 AND 180)",
            name="ck_deliveries_current_coordinates",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["courier_id"], ["couriers.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id"),
    )
    op.create_index(
        "ix_deliveries_status_created",
        "deliveries",
        ["status", "created_at"],
    )
    op.create_index(
        "ix_deliveries_courier_created",
        "deliveries",
        ["courier_id", "created_at"],
    )
    op.create_index(
        "uq_deliveries_active_courier",
        "deliveries",
        ["courier_id"],
        unique=True,
        postgresql_where=sa.text(
            "courier_id IS NOT NULL AND status IN "
            "('assigned', 'heading_to_restaurant', 'picked_up', "
            "'heading_to_customer')"
        ),
    )

    op.create_table(
        "delivery_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("delivery_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid()),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("previous_status", sa.String(length=32)),
        sa.Column("new_status", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("event_metadata", postgresql.JSONB(astext_type=sa.Text())),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "actor_type IN ('customer', 'store', 'courier', 'admin', 'system')",
            name="ck_delivery_events_actor_type",
        ),
        sa.ForeignKeyConstraint(
            ["delivery_id"], ["deliveries.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_delivery_events_delivery_created",
        "delivery_events",
        ["delivery_id", "created_at"],
    )

    op.create_table(
        "courier_locations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("delivery_id", sa.Uuid(), nullable=False),
        sa.Column("courier_id", sa.Uuid(), nullable=False),
        sa.Column("latitude", sa.Numeric(precision=10, scale=7), nullable=False),
        sa.Column("longitude", sa.Numeric(precision=10, scale=7), nullable=False),
        sa.Column("accuracy_m", sa.Numeric(precision=8, scale=2)),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
            name="ck_courier_locations_coordinates",
        ),
        sa.CheckConstraint(
            "accuracy_m IS NULL OR accuracy_m >= 0",
            name="ck_courier_locations_accuracy",
        ),
        sa.ForeignKeyConstraint(
            ["delivery_id"], ["deliveries.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["courier_id"], ["couriers.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_courier_locations_delivery_recorded",
        "courier_locations",
        ["delivery_id", "recorded_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_courier_locations_delivery_recorded",
        table_name="courier_locations",
    )
    op.drop_table("courier_locations")
    op.drop_index(
        "ix_delivery_events_delivery_created", table_name="delivery_events"
    )
    op.drop_table("delivery_events")
    op.drop_index(
        "uq_deliveries_active_courier", table_name="deliveries"
    )
    op.drop_index("ix_deliveries_courier_created", table_name="deliveries")
    op.drop_index("ix_deliveries_status_created", table_name="deliveries")
    op.drop_table("deliveries")
    op.drop_index("ix_couriers_store_active", table_name="couriers")
    op.drop_table("couriers")
    op.drop_index("ix_order_payments_status_created", table_name="order_payments")
    op.drop_index("ix_order_payments_order_created", table_name="order_payments")
    op.drop_table("order_payments")

    op.drop_constraint(
        "ck_order_events_event_type", "order_events", type_="check"
    )
    op.drop_constraint(
        "ck_order_events_actor_type", "order_events", type_="check"
    )
    op.drop_column("order_events", "event_metadata")
    op.alter_column(
        "order_events",
        "actor_user_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    # Restoring the phase-one constraint requires removing any non-test orders
    # first; rollback of a live deployment is a deliberate data operation.
    op.create_check_constraint(
        "ck_order_events_actor_type",
        "order_events",
        "actor_type IN ('customer', 'store', 'admin')",
    )
    op.create_check_constraint(
        "ck_order_events_event_type",
        "order_events",
        "event_type IN ('status_transition', 'cancellation_requested', "
        "'cancellation_decision')",
    )

    op.drop_constraint("ck_orders_payment_method", "orders", type_="check")
    op.drop_column("orders", "customer_note")
    op.drop_column("orders", "customer_phone_e164")
    op.drop_column("orders", "payment_method")
    op.create_check_constraint(
        "ck_orders_test_only", "orders", "is_test_order IS TRUE"
    )
