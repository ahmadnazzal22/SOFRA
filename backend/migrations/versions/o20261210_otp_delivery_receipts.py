"""Add otp_delivery_receipts for post-send delivery reconciliation.

Revision ID: o20261210otpreceipt
Revises: n20261208useremail
Create Date: 2026-12-10

A row records the provider message id returned by a successful OTP send so a
background worker can poll the provider acknowledgement by id. It deliberately
separates "provider accepted the request" from "device received/read it".
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "o20261210otpreceipt"
down_revision = "n20261208useremail"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "otp_delivery_receipts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("provider_message_id", sa.String(length=128), nullable=False),
        sa.Column("chat_id", sa.String(length=64), nullable=True),
        sa.Column("ack", sa.Integer(), nullable=True),
        sa.Column("ack_name", sa.String(length=16), nullable=True),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "check_attempts",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "provider IN ('whatsapp', 'sms')",
            name="ck_otp_delivery_receipts_provider",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'delivered', 'read', 'failed', 'unknown')",
            name="ck_otp_delivery_receipts_status",
        ),
        sa.CheckConstraint(
            "check_attempts >= 0",
            name="ck_otp_delivery_receipts_check_attempts",
        ),
        sa.ForeignKeyConstraint(
            ["code_id"],
            ["phone_verification_codes.id"],
            name="fk_otp_delivery_receipts_code",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_id", name="uq_otp_delivery_receipts_code"),
        sa.UniqueConstraint(
            "provider",
            "provider_message_id",
            name="uq_otp_delivery_receipts_provider_message",
        ),
    )
    op.create_index(
        "ix_otp_delivery_receipts_status_created",
        "otp_delivery_receipts",
        ["status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_otp_delivery_receipts_status_created",
        table_name="otp_delivery_receipts",
    )
    op.drop_table("otp_delivery_receipts")
