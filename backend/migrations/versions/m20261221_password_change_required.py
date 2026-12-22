"""Add password_change_required to users table."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "pw_change_req"
down_revision = "f03866d88101"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "password_change_required",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "password_change_required")
