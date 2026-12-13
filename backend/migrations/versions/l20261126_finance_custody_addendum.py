"""Additive payment-expiry and COD destination custody addendum.

This revision adds, without rewriting existing money rows:

* ``finance_payment_intents.expires_at`` — the approved 15-minute intent
  lifetime. Expiry is a local policy marker, never a provider failure verdict;
  a later verified provider capture can still settle the intent.
* ``courier_cod_destinations`` — an empty, versioned and operator-controlled
  register of approved transfer destinations. No beneficiary account or other
  real destination data is seeded.
* ``courier_cash_settlements.destination_version_id`` and
  ``destination_snapshot`` — an immutable snapshot of the destination that was
  approved when a settlement was declared.

Revision ID: l20261126financecustody
Revises: k20261126courierops
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "l20261126financecustody"
down_revision = "k20261126courierops"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "finance_payment_intents",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE finance_payment_intents
            SET expires_at = created_at + interval '15 minutes'
            WHERE expires_at IS NULL
            """
        )
    )
    op.alter_column(
        "finance_payment_intents",
        "expires_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("now() + interval '15 minutes'"),
    )
    op.create_index(
        "ix_finance_payment_expiry",
        "finance_payment_intents",
        ["expires_at", "status"],
    )

    op.create_table(
        "courier_cod_destinations",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("destination_ref", sa.String(length=200), nullable=False),
        sa.Column(
            "metadata_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'::json"),
        ),
        sa.Column(
            "status",
            sa.String(length=12),
            nullable=False,
            server_default="retired",
        ),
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
        sa.Column("activated_at", sa.DateTime(timezone=True)),
        sa.Column("retired_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "version > 0", name="ck_courier_cod_destination_version"
        ),
        sa.CheckConstraint(
            "status IN ('active', 'retired')",
            name="ck_courier_cod_destination_status",
        ),
        sa.UniqueConstraint(
            "version", name="uq_courier_cod_destination_version"
        ),
    )
    op.create_index(
        "ix_courier_cod_destinations_status",
        "courier_cod_destinations",
        ["status", "created_at"],
    )
    op.create_index(
        "uq_courier_cod_destination_active",
        "courier_cod_destinations",
        ["status"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    op.add_column(
        "courier_cash_settlements",
        sa.Column(
            "destination_version_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("courier_cod_destinations.id", ondelete="RESTRICT"),
            nullable=True,
        ),
    )
    op.add_column(
        "courier_cash_settlements",
        sa.Column("destination_snapshot", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("courier_cash_settlements", "destination_snapshot")
    op.drop_column("courier_cash_settlements", "destination_version_id")
    op.drop_index(
        "uq_courier_cod_destination_active",
        table_name="courier_cod_destinations",
    )
    op.drop_index(
        "ix_courier_cod_destinations_status",
        table_name="courier_cod_destinations",
    )
    op.drop_table("courier_cod_destinations")
    op.drop_index(
        "ix_finance_payment_expiry", table_name="finance_payment_intents"
    )
    op.drop_column("finance_payment_intents", "expires_at")
