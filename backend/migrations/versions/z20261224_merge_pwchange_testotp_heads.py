"""Merge password_change_required and test_otp_codes heads.

This is a schema no-op merge migration that resolves the multiple-head
state introduced when password_change_required (pw_change_req) and
test_otp_codes (t20261220testotp) both branched from f03866d88101.
Touches users.password_change_required and test_otp_codes.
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
