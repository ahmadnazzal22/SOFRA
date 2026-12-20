"""Add username for admin-created staff/courier accounts.

Revision ID: u20261211_user_username
Revises: o20261210otpreceipt
Create Date: 2026-12-11
"""
from alembic import op
import sqlalchemy as sa

revision = "u20261211_user_username"
down_revision = "o20261210otpreceipt"
branch_labels = None
depends_on = None


def _has_column(table: str, column: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return any(c["name"] == column for c in insp.get_columns(table))


def _has_index(table: str, name: str) -> bool:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    return any(ix["name"] == name for ix in insp.get_indexes(table))


def upgrade() -> None:
    if not _has_column("users", "username"):
        op.add_column("users", sa.Column("username", sa.String(64), nullable=True))
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_users_username_lower
        ON users (lower(username))
        WHERE username IS NOT NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_users_username_lower")
    if _has_column("users", "username"):
        op.drop_column("users", "username")
