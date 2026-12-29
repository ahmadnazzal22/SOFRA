"""Merge password-change and test OTP migration heads.

Both migrations intentionally descend from f03866d88101. This no-op merge
revision gives Alembic one unambiguous head while preserving both schema
changes in the migration graph.
"""

from __future__ import annotations

revision = "merge_pwchange_testotp"
down_revision = ("pw_change_req", "t20261220testotp")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
