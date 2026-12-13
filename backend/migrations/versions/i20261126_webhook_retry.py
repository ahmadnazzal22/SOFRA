"""Durable finance webhook failure queue.

Additive revision on the single head (``h20261125int``). It adds only the
columns needed to retry a signed webhook that failed during application. The
event identity, dedupe key and ordering columns are unchanged; no data is
seeded, rewritten or deleted.

The retained raw body and signature let the canonical finance service re-verify
and re-parse an event at its original receipt time. ``attempts`` and
``next_attempt_at`` give operators a bounded, auditable retry queue without a
second payment engine or a second webhook table.

Revision ID: i20261126whook
Revises: h20261125int
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "i20261126whook"
down_revision = "h20261125int"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "finance_webhook_events", sa.Column("raw_body", sa.LargeBinary(), nullable=True)
    )
    op.add_column(
        "finance_webhook_events",
        sa.Column("signature_header", sa.String(length=512), nullable=True),
    )
    op.add_column(
        "finance_webhook_events",
        sa.Column(
            "attempts",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
    )
    op.add_column(
        "finance_webhook_events",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "finance_webhook_events",
        sa.Column("last_error", sa.String(length=500), nullable=True),
    )
    op.create_index(
        "ix_finance_webhook_retry",
        "finance_webhook_events",
        ["status", "next_attempt_at"],
    )


def _assert_downgrade_safe() -> None:
    """Refuse to discard a retained signed body or a durable retry claim."""
    if context.is_offline_mode():
        return
    used = op.get_bind().scalar(
        sa.text(
            "SELECT COUNT(*) FROM finance_webhook_events "
            "WHERE raw_body IS NOT NULL "
            "OR signature_header IS NOT NULL "
            "OR attempts > 1 "
            "OR next_attempt_at IS NOT NULL "
            "OR last_error IS NOT NULL"
        )
    )
    if used:
        raise RuntimeError(
            "Refusing to drop non-empty webhook retry columns: "
            f"{used} event(s) still carry retry state."
        )


def downgrade() -> None:
    """Remove only this revision's additive columns; never touch event rows."""
    _assert_downgrade_safe()
    op.drop_index("ix_finance_webhook_retry", table_name="finance_webhook_events")
    op.drop_column("finance_webhook_events", "last_error")
    op.drop_column("finance_webhook_events", "next_attempt_at")
    op.drop_column("finance_webhook_events", "attempts")
    op.drop_column("finance_webhook_events", "signature_header")
    op.drop_column("finance_webhook_events", "raw_body")
