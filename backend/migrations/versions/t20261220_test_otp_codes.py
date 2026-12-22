"""Add test_otp_codes for shared persistent TestOtpProvider storage.

Revision ID: t20261220testotp
Revises: pw_change_req
Create Date: 2026-12-22

The TestOtpProvider previously kept OTP codes in a thread-safe in-memory
dict keyed by (phone_e164, purpose). That store is not shared across backend
instances and is lost on restart. This migration adds a durable
``test_otp_codes`` table so multiple backend instances against the same
Neon test database share a single OTP store that survives restarts.

Rows store the *encrypted* code (Fernet, key from ``AUTH_OTP_ENCRYPTION_KEY``)
rather than the plaintext 6-digit code, together with expiry, single-use
consumption and attempt tracking. The plaintext code is never persisted and
never logged. Authorized testers retrieve the decrypted code via the
protected /test/otp endpoint.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "t20261220testotp"
down_revision = "pw_change_req"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "test_otp_codes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("phone_e164", sa.String(length=16), nullable=False),
        sa.Column("purpose", sa.String(length=24), nullable=False),
        sa.Column("code", sa.String(length=256), nullable=False),
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "phone_e164 ~ '^[+][1-9][0-9]{7,14}$'",
            name="ck_test_otp_codes_phone_e164",
        ),
        sa.CheckConstraint(
            "purpose IN ('registration', 'password_reset', 'phone_change', "
            "'invitation_acceptance')",
            name="ck_test_otp_codes_purpose",
        ),
        sa.CheckConstraint(
            "length(code) > 0", name="ck_test_otp_codes_code_nonempty"
        ),
        sa.CheckConstraint(
            "attempt_count >= 0", name="ck_test_otp_codes_attempt_count"
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_test_otp_codes_expires_after_creation",
        ),
        sa.PrimaryKeyConstraint("id", name="test_otp_codes_pkey"),
    )
    op.create_index(
        "ix_test_otp_codes_phone_purpose_unconsumed",
        "test_otp_codes",
        ["phone_e164", "purpose"],
        unique=True,
        postgresql_where=sa.text("consumed_at IS NULL"),
    )
    op.create_index(
        "ix_test_otp_codes_expires_at",
        "test_otp_codes",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_test_otp_codes_expires_at", table_name="test_otp_codes"
    )
    op.drop_index(
        "ix_test_otp_codes_phone_purpose_unconsumed",
        table_name="test_otp_codes",
    )
    op.drop_table("test_otp_codes")
