"""Add customer profile-completion columns to users.

Revision ID: t20261205_user_profile
Revises: s20261205_admin_catalog
Create Date: 2026-12-05

The customer profile-completion flow (``app/api/routes/auth.py``) reads and
writes ``users.full_name`` and ``users.profile_completed``, but no migration in
the chain created those columns, so a freshly migrated database failed on the
first customer login (``UndefinedColumn: column "full_name" does not exist``).

This migration is strictly additive:

  users.full_name          VARCHAR(120) NULL
  users.profile_completed  BOOLEAN NOT NULL DEFAULT false

Existing rows stay valid and get ``profile_completed = false`` until the
customer submits a name. Downgrade drops only what this revision added.
"""
from alembic import op
import sqlalchemy as sa


revision = "t20261205_user_profile"
down_revision = "s20261205_admin_catalog"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return any(c["name"] == column for c in insp.get_columns(table))


def upgrade() -> None:
    if not _has_column("users", "full_name"):
        op.add_column("users", sa.Column("full_name", sa.String(120), nullable=True))
    if not _has_column("users", "profile_completed"):
        op.add_column(
            "users",
            sa.Column(
                "profile_completed",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            ),
        )


def downgrade() -> None:
    if _has_column("users", "profile_completed"):
        op.drop_column("users", "profile_completed")
    if _has_column("users", "full_name"):
        op.drop_column("users", "full_name")
