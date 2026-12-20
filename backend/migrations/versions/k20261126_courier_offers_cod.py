"""Courier availability, explicit delivery offers and COD cash custody.

Additive migration:

* ``courier_profiles`` �?? explicit online/offline state plus the latched COD
  wallet block;
* ``courier_offers`` �?? one live offer per order, with a partial unique index so
  two couriers can never hold a live offer for the same order;
* ``courier_cash_settlements`` �?? courier transfer declarations and the
  authorized confirmation that releases wallet balance.

Existing active couriers are backfilled ``offline``: an active account was never
evidence of availability, and the rollout must not silently issue offers. No
existing row is deleted or rewritten; downgrade removes only the three new
tables.

Revision ID: k20261126courierops
Revises: j20261126inbox
"""

from __future__ import annotations

import os

import sqlalchemy as sa
from alembic import op

revision = "k20261126courierops"
down_revision = "j20261126inbox"
branch_labels = None
depends_on = None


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
    if not _has_table("courier_profiles"):
        op.create_table(
            "courier_profiles",
            sa.Column(
                "user_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
                primary_key=True,
            ),
            sa.Column(
                "availability",
                sa.String(length=8),
                nullable=False,
                server_default="offline",
            ),
            sa.Column(
                "wallet_blocked",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
            sa.Column("wallet_blocked_at", sa.DateTime(timezone=True)),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.CheckConstraint(
                "availability IN ('online', 'offline')",
                name="ck_courier_profiles_availability",
            ),
            sa.CheckConstraint(
                "wallet_blocked_at IS NOT NULL OR wallet_blocked IS FALSE",
                name="ck_courier_profiles_block_timestamp",
            ),
        )

    if not _has_table("courier_offers"):
        op.create_table(
            "courier_offers",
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
                "created_by_user_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column(
                "status",
                sa.String(length=12),
                nullable=False,
                server_default="pending",
            ),
            sa.Column("expires_at", sa.DateTime(timezone=True)),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                nullable=False,
                server_default=sa.text("now()"),
            ),
            sa.Column("responded_at", sa.DateTime(timezone=True)),
            sa.Column("cancelled_at", sa.DateTime(timezone=True)),
            sa.Column(
                "accepted_delivery_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("order_deliveries.id", ondelete="RESTRICT"),
            ),
            sa.CheckConstraint(
                "status IN ('pending', 'accepted', 'rejected', 'cancelled', 'expired')",
                name="ck_courier_offers_status",
            ),
        )
    if _has_table("courier_offers"):
        if not _has_index("courier_offers", "uq_courier_offers_live_order"):
            op.create_index(
                "uq_courier_offers_live_order",
                "courier_offers",
                ["order_id"],
                unique=True,
                postgresql_where=sa.text("status = 'pending'"),
            )
        if not _has_index("courier_offers", "ix_courier_offers_courier_status"):
            op.create_index(
                "ix_courier_offers_courier_status",
                "courier_offers",
                ["courier_id", "status", "created_at"],
            )
        if not _has_index("courier_offers", "ix_courier_offers_order"):
            op.create_index(
                "ix_courier_offers_order",
                "courier_offers",
                ["order_id", "created_at"],
            )

    if not _has_table("courier_cash_settlements"):
        op.create_table(
            "courier_cash_settlements",
            sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
            sa.Column(
                "courier_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
                nullable=False,
            ),
            sa.Column("amount", sa.Numeric(10, 3), nullable=False),
            sa.Column(
                "currency", sa.String(length=3), nullable=False, server_default="JOD"
            ),
            sa.Column(
                "status",
                sa.String(length=12),
                nullable=False,
                server_default="pending",
            ),
            sa.Column("transfer_reference", sa.String(length=160)),
            sa.Column("note", sa.String(length=500)),
            sa.Column("idempotency_key", sa.String(length=200), nullable=False),
            sa.Column(
                "created_by_user_id",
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
            sa.Column(
                "confirmed_by_user_id",
                sa.Uuid(as_uuid=True),
                sa.ForeignKey("users.id", ondelete="RESTRICT"),
            ),
            sa.Column("confirmed_at", sa.DateTime(timezone=True)),
            sa.Column("rejected_at", sa.DateTime(timezone=True)),
            sa.Column("rejection_reason", sa.String(length=500)),
            sa.CheckConstraint("amount > 0", name="ck_courier_settlements_amount"),
            sa.CheckConstraint(
                "status IN ('pending', 'confirmed', 'rejected')",
                name="ck_courier_settlements_status",
            ),
            sa.CheckConstraint(
                "confirmed_at IS NULL OR confirmed_by_user_id IS NOT NULL",
                name="ck_courier_settlements_confirmer",
            ),
            sa.UniqueConstraint(
                "idempotency_key", name="uq_courier_settlements_idempotency"
            ),
        )
    if _has_table("courier_cash_settlements"):
        if not _has_index("courier_cash_settlements", "ix_courier_settlements_courier"):
            op.create_index(
                "ix_courier_settlements_courier",
                "courier_cash_settlements",
                ["courier_id", "status", "created_at"],
            )

    # Explicit state for existing couriers, without touching any other column.
    if _has_table("courier_profiles"):
        op.execute(
            sa.text(
                """
                INSERT INTO courier_profiles (user_id, availability)
                SELECT users.id, 'offline'
                FROM users
                JOIN roles ON roles.id = users.role_id
                WHERE roles.key = 'courier'
                ON CONFLICT (user_id) DO NOTHING
                """
            )
        )


def downgrade() -> None:
    if _has_table("courier_cash_settlements") and _has_index("courier_cash_settlements", "ix_courier_settlements_courier"):
        op.drop_index("ix_courier_settlements_courier", table_name="courier_cash_settlements")
    if _has_table("courier_cash_settlements"):
        op.drop_table("courier_cash_settlements")
    if _has_table("courier_offers") and _has_index("courier_offers", "ix_courier_offers_order"):
        op.drop_index("ix_courier_offers_order", table_name="courier_offers")
    if _has_table("courier_offers") and _has_index("courier_offers", "ix_courier_offers_courier_status"):
        op.drop_index("ix_courier_offers_courier_status", table_name="courier_offers")
    if _has_table("courier_offers") and _has_index("courier_offers", "uq_courier_offers_live_order"):
        op.drop_index("uq_courier_offers_live_order", table_name="courier_offers")
    if _has_table("courier_offers"):
        op.drop_table("courier_offers")
    if _has_table("courier_profiles"):
        op.drop_table("courier_profiles")
