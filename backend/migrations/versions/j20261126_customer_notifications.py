"""Customer notification inbox table.

Additive revision on the single head (``i20261126whook``). It creates one new
table with its own constraints and indexes; no existing table, column or row is
touched, and the WhatsApp/push outbox is left exactly as it was.

Inbox rows are written by the order/delivery lifecycle inside the same
transaction as the business change, so this table must exist before those code
paths run. The unique ``(user_id, dedupe_key)`` constraint is what makes a
retried or doubly reported event produce a single notification.

Revision ID: j20261126inbox
Revises: i20261126whook
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "j20261126inbox"
down_revision = "i20261126whook"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_notifications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(length=48), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("entity_type", sa.String(length=32), nullable=True),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("dedupe_key", sa.String(length=200), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "entity_type IS NULL OR entity_type IN ('order')",
            name="ck_customer_notifications_entity_type",
        ),
        sa.CheckConstraint(
            "(entity_type IS NULL) = (entity_id IS NULL)",
            name="ck_customer_notifications_entity_pair",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_customer_notifications_user",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_customer_notifications"),
        sa.UniqueConstraint(
            "user_id", "dedupe_key", name="uq_customer_notifications_dedupe"
        ),
    )
    op.create_index(
        "ix_customer_notifications_inbox",
        "customer_notifications",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_customer_notifications_unread",
        "customer_notifications",
        ["user_id", "read_at"],
    )


def _assert_downgrade_safe() -> None:
    """Refuse to drop the inbox once it holds rows a customer has seen."""

    if context.is_offline_mode():
        return
    rows = op.get_bind().scalar(
        sa.text("SELECT COUNT(*) FROM customer_notifications")
    )
    if rows:
        raise RuntimeError(
            "Refusing to drop a non-empty customer inbox: "
            f"{rows} notification(s) already exist."
        )


def downgrade() -> None:
    _assert_downgrade_safe()
    op.drop_index(
        "ix_customer_notifications_unread", table_name="customer_notifications"
    )
    op.drop_index(
        "ix_customer_notifications_inbox", table_name="customer_notifications"
    )
    op.drop_table("customer_notifications")
