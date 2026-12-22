"""Add test-only order snapshots and status audit events.

Revision ID: d20261115ord
Revises: d20261114zrq
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op
from geoalchemy2 import Geometry

revision = "d20261115ord"
down_revision = "d20261114zrq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=24), server_default="pending", nullable=False
        ),
        sa.Column(
            "payment_status",
            sa.String(length=16),
            server_default="unpaid",
            nullable=False,
        ),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("subtotal", sa.Numeric(10, 3), nullable=False),
        sa.Column("delivery_fee", sa.Numeric(10, 3), nullable=False),
        sa.Column("total", sa.Numeric(10, 3), nullable=False),
        sa.Column("delivery_address", sa.String(length=512), nullable=False),
        sa.Column("latitude", sa.Numeric(10, 7), nullable=False),
        sa.Column("longitude", sa.Numeric(10, 7), nullable=False),
        sa.Column(
            "delivery_location",
            Geometry(geometry_type="POINT", srid=4326, spatial_index=False),
            nullable=False,
        ),
        sa.Column("delivery_fee_source", sa.String(length=64), nullable=False),
        sa.Column(
            "is_test_order",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("cancel_request_by", sa.String(length=16), nullable=True),
        sa.Column("cancel_request_status", sa.String(length=16), nullable=True),
        sa.Column("cancel_request_reason", sa.Text(), nullable=True),
        sa.Column(
            "cancel_request_created_at", sa.DateTime(timezone=True), nullable=True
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
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'preparing', 'ready', "
            "'out_for_delivery', 'delivered', 'rejected', 'cancelled')",
            name="ck_orders_status",
        ),
        sa.CheckConstraint(
            "payment_status IN ('unpaid', 'pending', 'paid', 'failed', 'refunded')",
            name="ck_orders_payment_status",
        ),
        sa.CheckConstraint(
            "cancel_request_by IS NULL OR cancel_request_by IN ('customer', 'store')",
            name="ck_orders_cancel_request_by",
        ),
        sa.CheckConstraint(
            "cancel_request_status IS NULL OR cancel_request_status "
            "IN ('pending', 'approved', 'rejected')",
            name="ck_orders_cancel_request_status",
        ),
        sa.CheckConstraint("subtotal >= 0", name="ck_orders_subtotal_nonnegative"),
        sa.CheckConstraint(
            "delivery_fee >= 0", name="ck_orders_delivery_fee_nonnegative"
        ),
        sa.CheckConstraint("total >= 0", name="ck_orders_total_nonnegative"),
        sa.CheckConstraint(
            "latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
            name="ck_orders_delivery_coordinates",
        ),
        sa.CheckConstraint("is_test_order IS TRUE", name="ck_orders_test_only"),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "customer_id",
            "idempotency_key",
            name="uq_orders_customer_idempotency_key",
        ),
        if_not_exists=True,
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_orders_customer_created ON orders (customer_id, created_at)'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_orders_store_created ON orders (store_id, created_at)'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_orders_status_created ON orders (status, created_at)'
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_orders_delivery_location_gist ON orders USING gist (delivery_location)'
    )

    op.create_table(
        "order_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("item_name", sa.String(length=160), nullable=False),
        sa.Column("item_description", sa.Text(), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(10, 3), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("line_total", sa.Numeric(10, 3), nullable=False),
        sa.CheckConstraint("quantity > 0", name="ck_order_items_quantity_positive"),
        sa.CheckConstraint(
            "unit_price > 0", name="ck_order_items_unit_price_positive"
        ),
        sa.CheckConstraint(
            "line_total > 0", name="ck_order_items_line_total_positive"
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_order_items_order_id ON order_items (order_id)'
    )

    op.create_table(
        "order_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=False),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("previous_status", sa.String(length=24), nullable=True),
        sa.Column("new_status", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "actor_type IN ('customer', 'store', 'admin')",
            name="ck_order_events_actor_type",
        ),
        sa.CheckConstraint(
            "event_type IN ('status_transition', 'cancellation_requested', "
            "'cancellation_decision')",
            name="ck_order_events_event_type",
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["actor_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_order_events_order_created ON order_events (order_id, created_at)'
    )


def downgrade() -> None:
    has_orders = False
    if not context.is_offline_mode():
        has_orders = op.get_bind().scalar(
            sa.text("SELECT EXISTS (SELECT 1 FROM orders)")
        )
    if has_orders:
        raise RuntimeError("Refusing to remove persisted orders and their snapshots.")
    op.drop_index("ix_order_events_order_created", table_name="order_events")
    op.drop_table("order_events")
    op.drop_index("ix_order_items_order_id", table_name="order_items")
    op.drop_table("order_items")
    op.drop_index("ix_orders_delivery_location_gist", table_name="orders")
    op.drop_index("ix_orders_status_created", table_name="orders")
    op.drop_index("ix_orders_store_created", table_name="orders")
    op.drop_index("ix_orders_customer_created", table_name="orders")
    op.drop_table("orders")
