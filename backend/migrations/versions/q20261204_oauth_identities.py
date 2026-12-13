"""Link a verified Google subject to exactly one SOFRA user.

Additive migration for the customer interface closure (Task 73203).

SOFRA stays phone-first: ``users.phone_e164`` is still required, still unique
and still has to be verified, and an OAuth identity is only ever a *link* to an
existing account. No column on ``users`` is altered, no row is rewritten and no
password rule is relaxed, so a Google sign-in can neither invent an account nor
skip phone verification.

Revision ID: q20261204oauthidentities
Revises: k20261202courier
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "q20261204oauthidentities"
down_revision = "k20261202courier"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "oauth_identities",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column(
            "email_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "provider IN ('google')", name="ck_oauth_identities_provider"
        ),
        sa.UniqueConstraint(
            "provider", "subject", name="uq_oauth_identities_provider_subject"
        ),
        sa.UniqueConstraint(
            "user_id", "provider", name="uq_oauth_identities_user_provider"
        ),
    )


def downgrade() -> None:
    op.drop_table("oauth_identities")
