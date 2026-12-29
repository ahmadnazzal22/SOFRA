"""Merge password-change and test-OTP migration heads.

This is a schema no-op merge migration. Both parent revisions are retained:
- pw_change_req: adds users.password_change_required
- t20261220testotp: adds the persistent test OTP store

Keeping both parents prevents Alembic from reporting multiple heads and
preserves both schema changes.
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
