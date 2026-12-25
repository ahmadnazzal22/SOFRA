"""Assistant order confirmation tokens.

Revision ID: d20261119confirm
Revises: d20261119assistant

Additive only. Tokens are stored as SHA-256 digests and bind a user, cart
fingerprint, authoritative total and short expiry. The existing order service
remains the only order-creation path.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d20261119confirm"
down_revision = "d20261119assistant"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_order_confirmations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid()),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128)),
        sa.Column("total", sa.Numeric(precision=10, scale=3), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("order_id", sa.Uuid()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "total >= 0", name="ck_assistant_confirmations_total"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["assistant_conversations.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["orders.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        "ix_assistant_confirmations_user_expires",
        "assistant_order_confirmations",
        ["user_id", "expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_assistant_confirmations_user_expires",
        table_name="assistant_order_confirmations",
    )
    op.drop_table("assistant_order_confirmations")
