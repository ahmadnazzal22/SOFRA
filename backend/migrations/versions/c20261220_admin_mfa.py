"""Add admin MFA tables (credentials, enrollment requests, login challenges)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "c20261220adminmfa"
down_revision = "c20261111invotp"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin_mfa_credentials",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("encrypted_secret", postgresql.BYTEA(), nullable=False),
        sa.Column(
            "enabled_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_counter", sa.BigInteger()),
        sa.Column(
            "failed_attempts",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("blocked_until", sa.DateTime(timezone=True)),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "failed_attempts >= 0",
            name="ck_admin_mfa_credentials_failed_attempts",
        ),
        sa.CheckConstraint(
            "length(encrypted_secret) >= 29",
            name="ck_admin_mfa_credentials_secret_ciphertext",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="admin_mfa_credentials_user_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("user_id", name="admin_mfa_credentials_pkey"),
    )
    op.create_table(
        "admin_mfa_enrollment_requests",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "requested_by_user_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("encrypted_secret", postgresql.BYTEA(), nullable=False),
        sa.Column("last_used_counter", sa.BigInteger()),
        sa.Column(
            "replaces_existing",
            sa.Boolean(),
            server_default="false",
            nullable=False,
        ),
        sa.Column(
            "requested_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_by_user_id", postgresql.UUID(as_uuid=True)),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("rejected_by_user_id", postgresql.UUID(as_uuid=True)),
        sa.Column("rejected_at", sa.DateTime(timezone=True)),
        sa.Column("activated_at", sa.DateTime(timezone=True)),
        sa.Column(
            "failed_attempts",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.CheckConstraint(
            "activated_at IS NULL OR approved_at IS NOT NULL",
            name="ck_admin_mfa_enrollment_requests_approval_required",
        ),
        sa.CheckConstraint(
            "expires_at > requested_at",
            name="ck_admin_mfa_enrollment_requests_expiry",
        ),
        sa.CheckConstraint(
            "failed_attempts >= 0",
            name="ck_admin_mfa_enrollment_requests_failed_attempts",
        ),
        sa.CheckConstraint(
            "length(encrypted_secret) >= 29",
            name="ck_admin_mfa_enrollment_requests_secret_ciphertext",
        ),
        sa.CheckConstraint(
            "approved_at IS NULL OR rejected_at IS NULL",
            name="ck_admin_mfa_enrollment_requests_single_decision",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_user_id"],
            ["users.id"],
            name="admin_mfa_enrollment_requests_approved_by_user_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["rejected_by_user_id"],
            ["users.id"],
            name="admin_mfa_enrollment_requests_rejected_by_user_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"],
            ["users.id"],
            name="admin_mfa_enrollment_requests_requested_by_user_id_fkey",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="admin_mfa_enrollment_requests_user_id_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="admin_mfa_enrollment_requests_pkey"),
    )
    op.create_index(
        "ix_admin_mfa_enrollment_requests_subject_state",
        "admin_mfa_enrollment_requests",
        ["user_id", "requested_at"],
        unique=False,
    )
    op.create_table(
        "admin_mfa_login_challenges",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("purpose", sa.String(length=16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "failed_attempts",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("blocked_until", sa.DateTime(timezone=True)),
        sa.Column("enrollment_request_id", postgresql.UUID(as_uuid=True)),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="ck_admin_mfa_login_challenges_expiry",
        ),
        sa.CheckConstraint(
            "failed_attempts >= 0",
            name="ck_admin_mfa_login_challenges_failed_attempts",
        ),
        sa.CheckConstraint(
            "length(token_hash) = 64",
            name="ck_admin_mfa_login_challenges_hash_length",
        ),
        sa.CheckConstraint(
            "purpose IN ('login', 'enrollment')",
            name="ck_admin_mfa_login_challenges_purpose",
        ),
        sa.ForeignKeyConstraint(
            ["enrollment_request_id"],
            ["admin_mfa_enrollment_requests.id"],
            name="fk_admin_mfa_login_challenges_enrollment_request",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="admin_mfa_login_challenges_user_id_fkey",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="admin_mfa_login_challenges_pkey"),
        sa.UniqueConstraint(
            "token_hash", name="admin_mfa_login_challenges_token_hash_key"
        ),
    )
    op.create_index(
        "ix_admin_mfa_login_challenges_user_expiry",
        "admin_mfa_login_challenges",
        ["user_id", "expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_admin_mfa_login_challenges_user_expiry",
        table_name="admin_mfa_login_challenges",
    )
    op.drop_table("admin_mfa_login_challenges")
    op.drop_index(
        "ix_admin_mfa_enrollment_requests_subject_state",
        table_name="admin_mfa_enrollment_requests",
    )
    op.drop_table("admin_mfa_enrollment_requests")
    op.drop_table("admin_mfa_credentials")
