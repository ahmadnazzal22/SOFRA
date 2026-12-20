"""assistant memory consent and records

Revision ID: d20261117assistantmemory
Revises: d20261116storebranch
Create Date: 2026-11-17 00:00:00.000000
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "d20261117assistantmemory"
down_revision = "d20261116storebranch"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "assistant_memory_consents",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "allowed_scopes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("consent_text_version", sa.String(length=64), nullable=True),
        sa.Column("granted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_assistant_memory_consents_user_id"),
    )
    op.create_index(
        "ix_assistant_memory_consents_user_enabled",
        "assistant_memory_consents",
        ["user_id", "enabled"],
        unique=False,
    )

    op.create_table(
        "assistant_memory_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "scope",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'preferences'"),
        ),
        sa.Column("key", sa.String(length=120), nullable=True),
        sa.Column("value_text", sa.Text(), nullable=False),
        sa.Column(
            "source",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'user'"),
        ),
        sa.Column(
            "active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "source IN ('user', 'system', 'assistant_confirmed')",
            name="ck_assistant_memory_records_source",
        ),
        sa.CheckConstraint(
            "char_length(value_text) > 0",
            name="ck_assistant_memory_records_value_not_empty",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_assistant_memory_records_user_id",
        "assistant_memory_records",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_assistant_memory_records_user_scope",
        "assistant_memory_records",
        ["user_id", "scope"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_assistant_memory_records_user_scope", table_name="assistant_memory_records"
    )
    op.drop_index(
        "ix_assistant_memory_records_user_id", table_name="assistant_memory_records"
    )
    op.drop_table("assistant_memory_records")
    op.drop_index(
        "ix_assistant_memory_consents_user_enabled",
        table_name="assistant_memory_consents",
    )
    op.drop_table("assistant_memory_consents")
