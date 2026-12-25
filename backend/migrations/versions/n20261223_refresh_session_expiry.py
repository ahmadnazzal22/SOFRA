"""Add absolute/idle expiry columns to refresh_sessions (H-01).

Revision ID: refresh_expiry
Revises: pw_change_req
"""

from __future__ import annotations

from alembic import op

revision = "refresh_expiry"
down_revision = "pw_change_req"
branch_labels = None
depends_on = None

_SCHEMA = "sofra_core"
_TABLE = "refresh_sessions"
_EXPIRY_CHECK = "ck_refresh_sessions_expiry_after_creation"


def upgrade() -> None:
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" '
        'ADD COLUMN IF NOT EXISTS "expires_at" TIMESTAMPTZ'
    )
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" '
        'ADD COLUMN IF NOT EXISTS "last_used_at" TIMESTAMPTZ'
    )
    # Backfill from the real creation time so existing sessions get a bounded
    # lifetime instead of a fresh 30-day window measured from the migration.
    op.execute(
        f'UPDATE "{_SCHEMA}"."{_TABLE}" '
        'SET "expires_at" = "created_at" + INTERVAL \'30 days\' '
        'WHERE "expires_at" IS NULL'
    )
    op.execute(
        f'UPDATE "{_SCHEMA}"."{_TABLE}" SET "last_used_at" = "created_at" '
        'WHERE "last_used_at" IS NULL'
    )
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" ALTER COLUMN "expires_at" SET NOT NULL'
    )
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" ALTER COLUMN "last_used_at" SET NOT NULL'
    )
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" ALTER COLUMN "expires_at" '
        "SET DEFAULT (now() + INTERVAL '30 days')"
    )
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" ALTER COLUMN "last_used_at" SET DEFAULT now()'
    )
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" '
        f'DROP CONSTRAINT IF EXISTS "{_EXPIRY_CHECK}"'
    )
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" ADD CONSTRAINT "{_EXPIRY_CHECK}" '
        'CHECK ("expires_at" > "created_at")'
    )


def downgrade() -> None:
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" '
        f'DROP CONSTRAINT IF EXISTS "{_EXPIRY_CHECK}"'
    )
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" DROP COLUMN IF EXISTS "last_used_at"'
    )
    op.execute(
        f'ALTER TABLE "{_SCHEMA}"."{_TABLE}" DROP COLUMN IF EXISTS "expires_at"'
    )
