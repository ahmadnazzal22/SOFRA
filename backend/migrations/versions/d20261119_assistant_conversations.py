"""Assistant conversation persistence.

Revision ID: d20261119assistant
Revises: d20261118ordering

Additive only.  No ordering, payment, delivery or authentication table is
modified.  Conversations and messages are owned by an authenticated user and
are deleted with that user; messages are ordered by a per-conversation
sequence so equal timestamps cannot reorder a turn.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d20261119assistant"
down_revision = "d20261118ordering"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="active",
            nullable=False,
        ),
        sa.Column(
            "locale",
            sa.String(length=16),
            server_default="ar-JO",
            nullable=False,
        ),
        sa.Column("summary", sa.Text()),
        sa.Column(
            "state",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "last_message_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "retention_expires_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now() + interval '30 days'"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('active', 'closed')",
            name="ck_assistant_conversations_status",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_assistant_conversations_user_last_message",
        "assistant_conversations",
        ["user_id", "last_message_at"],
    )

    op.create_table(
        "assistant_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column(
            "content",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("tool_name", sa.String(length=64)),
        sa.Column("tool_call_id", sa.String(length=128)),
        sa.Column("tool_status", sa.String(length=16)),
        sa.Column("trace_id", sa.String(length=32)),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("redacted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "role IN ('user', 'assistant', 'tool', 'system')",
            name="ck_assistant_messages_role",
        ),
        sa.CheckConstraint(
            "tool_status IS NULL OR tool_status IN "
            "('ok', 'error', 'clarification', 'rejected')",
            name="ck_assistant_messages_tool_status",
        ),
        sa.CheckConstraint(
            "sequence > 0",
            name="ck_assistant_messages_sequence_positive",
        ),
        sa.ForeignKeyConstraint(
            ["conversation_id"],
            ["assistant_conversations.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "conversation_id",
            "sequence",
            name="uq_assistant_messages_conversation_sequence",
        ),
    )
    op.create_index(
        "ix_assistant_messages_conversation_created",
        "assistant_messages",
        ["conversation_id", "created_at"],
    )
    op.create_index(
        "ix_assistant_messages_trace_id",
        "assistant_messages",
        ["trace_id"],
    )

def downgrade() -> None:
    op.drop_index(
        "ix_assistant_messages_trace_id", table_name="assistant_messages"
    )
    op.drop_index(
        "ix_assistant_messages_conversation_created",
        table_name="assistant_messages",
    )
    op.drop_table("assistant_messages")
    op.drop_index(
        "ix_assistant_conversations_user_last_message",
        table_name="assistant_conversations",
    )
    op.drop_table("assistant_conversations")
