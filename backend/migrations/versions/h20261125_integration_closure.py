"""Integration closure: outbox, rate-limit events, courier acceptance.

Additive revision on the single head (``g20261124scope``). It never rewrites the
Phase C/D history and seeds no data.

What is added:

* ``notification_outbox`` — a real transactional outbox. The notification
  intent is written inside the same PostgreSQL transaction as the order change,
  so a rollback removes both and a crash after commit leaves the row for the
  worker. ``dedupe_key`` is unique, status moves pending → processing → sent |
  failed, and ``locked_at`` lets a stuck worker's rows be reclaimed.
* ``rate_limit_events`` — small append-only counter used by the order/quote
  guards; counting happens under a transaction-scoped advisory lock.
* ``order_deliveries.accepted_at`` / ``accepted_by_user_id`` — the courier's
  explicit acceptance of an assigned task (idempotent, cleared on reassignment).
* ``ck_order_events_event_type`` gains ``courier_accepted`` so the audit trail
  records the acceptance.

Downgrade refuses to drop the outbox or the counter table while they still hold
rows, and otherwise removes only what this revision created.

Revision ID: h20261125int
Revises: g20261124scope
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision = "h20261125int"
down_revision = "g20261124scope"
branch_labels = None
depends_on = None

_EVENT_TYPES_V2 = (
    "event_type IN ('status_transition', 'cancellation_requested', "
    "'cancellation_decision', 'courier_assigned', 'courier_picked_up', "
    "'courier_location', 'delivery_completed')"
)
_EVENT_TYPES_V3 = (
    "event_type IN ('status_transition', 'cancellation_requested', "
    "'cancellation_decision', 'courier_assigned', 'courier_accepted', "
    "'courier_picked_up', 'courier_location', 'delivery_completed')"
)


def upgrade() -> None:
    op.create_table(
        "notification_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=True),
        sa.Column("destination", sa.String(length=320), nullable=False),
        sa.Column(
            "payload",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("dedupe_key", sa.String(length=200), nullable=False),
        sa.Column(
            "status", sa.String(length=16), server_default="pending", nullable=False
        ),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(length=64), nullable=True),
        sa.Column("provider_message_id", sa.String(length=200), nullable=True),
        sa.Column("last_error", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "channel IN ('whatsapp', 'push')",
            name="ck_notification_outbox_channel",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'processing', 'sent', 'failed')",
            name="ck_notification_outbox_status",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_notification_outbox_attempts"),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_key", name="uq_notification_outbox_dedupe"),
    )
    op.create_index(
        "ix_notification_outbox_ready",
        "notification_outbox",
        ["status", "next_attempt_at"],
    )
    op.create_index(
        "ix_notification_outbox_order",
        "notification_outbox",
        ["order_id", "created_at"],
    )

    op.create_table(
        "rate_limit_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("scope", sa.String(length=40), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_rate_limit_events_window",
        "rate_limit_events",
        ["scope", "key_hash", "occurred_at"],
    )

    op.add_column(
        "order_deliveries",
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "order_deliveries",
        sa.Column("accepted_by_user_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_order_deliveries_accepted_by",
        "order_deliveries",
        "users",
        ["accepted_by_user_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.drop_constraint("ck_order_events_event_type", "order_events", type_="check")
    op.create_check_constraint(
        "ck_order_events_event_type", "order_events", _EVENT_TYPES_V3
    )


def downgrade() -> None:
    if not context.is_offline_mode():
        connection = op.get_bind()
        for table in ("notification_outbox", "rate_limit_events"):
            has_data = connection.scalar(
                sa.select(sa.literal(1))
                .select_from(sa.table(table, sa.column("id")))
                .limit(1)
            )
            if has_data:
                raise RuntimeError(
                    f"Refusing to drop non-empty {table}; queued notifications and "
                    "rate-limit history must be preserved."
                )
    op.drop_constraint("ck_order_events_event_type", "order_events", type_="check")
    op.create_check_constraint(
        "ck_order_events_event_type", "order_events", _EVENT_TYPES_V2
    )
    op.drop_constraint(
        "fk_order_deliveries_accepted_by", "order_deliveries", type_="foreignkey"
    )
    op.drop_column("order_deliveries", "accepted_by_user_id")
    op.drop_column("order_deliveries", "accepted_at")
    op.drop_index("ix_rate_limit_events_window", table_name="rate_limit_events")
    op.drop_table("rate_limit_events")
    op.drop_index("ix_notification_outbox_order", table_name="notification_outbox")
    op.drop_index("ix_notification_outbox_ready", table_name="notification_outbox")
    op.drop_table("notification_outbox")
