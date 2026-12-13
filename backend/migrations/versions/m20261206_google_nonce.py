"""Add google_nonces table for server-issued Google Sign-In nonces."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "m20261206google_nonce"
down_revision = "t20261205_user_profile"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "google_nonces",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("nonce", sa.String(length=256), nullable=False),
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "length(nonce) >= 32", name="ck_google_nonces_min_length"
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name="ck_google_nonces_expires_after_creation"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_google_nonces_expires_at", "google_nonces", ["expires_at"], unique=False
    )
    op.create_index(
        "uq_google_nonces_unconsumed",
        "google_nonces",
        ["nonce"],
        unique=True,
        postgresql_where=sa.text("consumed_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_google_nonces_unconsumed", table_name="google_nonces")
    op.drop_index("ix_google_nonces_expires_at", table_name="google_nonces")
    op.drop_table("google_nonces")
