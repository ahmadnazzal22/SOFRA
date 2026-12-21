"""Add administrative MFA credentials and short-lived challenges."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c20261113mfa"
down_revision = "c20261112audit"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "refresh_sessions",
        sa.Column(
            "mfa_verified", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
    )
    op.create_table(
        "admin_mfa_credentials",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("encrypted_secret", sa.LargeBinary(), nullable=False),
        sa.Column(
            "enabled_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_counter", sa.BigInteger(), nullable=True),
        sa.Column("failed_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "length(encrypted_secret) >= 29",
            name="ck_admin_mfa_credentials_secret_ciphertext",
        ),
        sa.CheckConstraint(
            "failed_attempts >= 0", name="ck_admin_mfa_credentials_failed_attempts"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("user_id"),
        if_not_exists=True,
    )
    op.create_table(
        "admin_mfa_login_challenges",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "length(token_hash) = 64", name="ck_admin_mfa_login_challenges_hash_length"
        ),
        sa.CheckConstraint(
            "purpose IN ('login', 'enrollment')",
            name="ck_admin_mfa_login_challenges_purpose",
        ),
        sa.CheckConstraint(
            "failed_attempts >= 0", name="ck_admin_mfa_login_challenges_failed_attempts"
        ),
        sa.CheckConstraint(
            "expires_at > created_at", name="ck_admin_mfa_login_challenges_expiry"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
        if_not_exists=True,
    )
    op.create_index(
        "ix_admin_mfa_login_challenges_user_expiry",
        "admin_mfa_login_challenges",
        ["user_id", "expires_at"],
    )
    op.create_table(
        "admin_mfa_enrollment_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("encrypted_secret", sa.LargeBinary(), nullable=False),
        sa.Column("last_used_counter", sa.BigInteger(), nullable=True),
        sa.Column(
            "replaces_existing", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_attempts", sa.Integer(), server_default="0", nullable=False),
        sa.CheckConstraint(
            "length(encrypted_secret) >= 29",
            name="ck_admin_mfa_enrollment_requests_secret_ciphertext",
        ),
        sa.CheckConstraint(
            "expires_at > requested_at", name="ck_admin_mfa_enrollment_requests_expiry"
        ),
        sa.CheckConstraint(
            "approved_at IS NULL OR rejected_at IS NULL",
            name="ck_admin_mfa_enrollment_requests_single_decision",
        ),
        sa.CheckConstraint(
            "activated_at IS NULL OR approved_at IS NOT NULL",
            name="ck_admin_mfa_enrollment_requests_approval_required",
        ),
        sa.CheckConstraint(
            "failed_attempts >= 0",
            name="ck_admin_mfa_enrollment_requests_failed_attempts",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["rejected_by_user_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_index(
        "ix_admin_mfa_enrollment_requests_subject_state",
        "admin_mfa_enrollment_requests",
        ["user_id", "requested_at"],
    )
    op.add_column(
        "admin_mfa_login_challenges",
        sa.Column("enrollment_request_id", sa.Uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_admin_mfa_login_challenges_enrollment_request",
        "admin_mfa_login_challenges",
        "admin_mfa_enrollment_requests",
        ["enrollment_request_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_admin_mfa_login_challenges_enrollment_request",
        "admin_mfa_login_challenges",
        type_="foreignkey",
    )
    op.drop_column("admin_mfa_login_challenges", "enrollment_request_id")
    op.drop_index(
        "ix_admin_mfa_enrollment_requests_subject_state",
        table_name="admin_mfa_enrollment_requests",
    )
    op.drop_table("admin_mfa_enrollment_requests")
    op.drop_index(
        "ix_admin_mfa_login_challenges_user_expiry",
        table_name="admin_mfa_login_challenges",
    )
    op.drop_table("admin_mfa_login_challenges")
    op.drop_table("admin_mfa_credentials")
    op.drop_column("refresh_sessions", "mfa_verified")
