"""Merge the password-change and test OTP migration heads.

This is a graph-only merge: both parent revisions retain their schema
changes, and Alembic can safely upgrade the single resulting head.
"""

from __future__ import annotations

revision = "merge_pw_change_req_testotp"
down_revision = ("pw_change_req", "t20261220testotp")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
