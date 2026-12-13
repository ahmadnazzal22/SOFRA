"""Deployment-wide scheduler control state and worker heartbeats.

Adds two operational tables and no money columns:

* ``finance_scheduler_control`` — one row per finance scheduler. Pause/resume is
  a compare-and-set on ``state_version``, so every API worker reads the same
  decision and two operators cannot silently overwrite each other.
* ``finance_scheduler_workers`` — one heartbeat per process that runs the
  scheduler, recording the control version it last observed. This is how an
  operator distinguishes a paused-and-compliant worker from a stale or
  non-converged one.

No row is seeded here: the absence of a control row means "never paused", and
the environment flag remains the master switch. Nothing in this revision changes
refund, payment or ledger behaviour.

Revision ID: m20261126schedulercontrol
Revises: l20261126financecustody
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "m20261126schedulercontrol"
down_revision = "l20261126financecustody"
branch_labels = None
depends_on = None


def _assert_downgrade_safe() -> None:
    """Never drop a persisted pause: that would silently resume settlements."""
    if context.is_offline_mode():
        return
    paused = op.get_bind().scalar(
        sa.text(
            "SELECT 1 FROM finance_scheduler_control "
            "WHERE state = 'paused' LIMIT 1"
        )
    )
    if paused:
        raise RuntimeError(
            "Refusing to drop a persisted scheduler pause; resume the scheduler "
            "deliberately before downgrading."
        )


def upgrade() -> None:
    op.create_table(
        "finance_scheduler_control",
        sa.Column("key", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "state",
            sa.String(length=16),
            nullable=False,
            server_default="running",
        ),
        sa.Column(
            "state_version",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column("reason", sa.String(length=256), nullable=True),
        sa.Column(
            "updated_by",
            sa.String(length=120),
            nullable=False,
            server_default="system",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "state IN ('running','paused')", name="ck_finance_scheduler_state"
        ),
        sa.CheckConstraint(
            "state_version > 0", name="ck_finance_scheduler_version"
        ),
    )

    op.create_table(
        "finance_scheduler_workers",
        sa.Column("worker_id", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column("hostname", sa.String(length=120), nullable=False),
        sa.Column("pid", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "state",
            sa.String(length=16),
            nullable=False,
            server_default="running",
        ),
        sa.Column(
            "observed_version",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_status", sa.String(length=32), nullable=True),
        sa.Column("last_run_duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "consecutive_failures",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.CheckConstraint(
            "state IN ('running','paused','stopped')",
            name="ck_finance_scheduler_worker_state",
        ),
    )
    op.create_index(
        "ix_finance_scheduler_worker_heartbeat",
        "finance_scheduler_workers",
        ["heartbeat_at"],
    )


def downgrade() -> None:
    _assert_downgrade_safe()
    op.drop_index(
        "ix_finance_scheduler_worker_heartbeat",
        table_name="finance_scheduler_workers",
    )
    op.drop_table("finance_scheduler_workers")
    op.drop_table("finance_scheduler_control")
