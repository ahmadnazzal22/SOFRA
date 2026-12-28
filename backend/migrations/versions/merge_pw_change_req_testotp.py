"""Merge the password-change and test OTP migration heads.

The Render bootstrap runs Alembic upgrade head. The two independent
heads must be joined so deployments can apply both migration branches and
start the backend normally.
"""

from __future__ import annotations

# revision identifiers, used by Alembic.
revision = "merge_pw_change_req_testotp"
down_revision = ("pw_change_req", "t20261220testotp")
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Both parent revisions contain their own schema changes.
    pass


def downgrade() -> None:
    # A merge revision adds no schema objects of its own.
    pass
