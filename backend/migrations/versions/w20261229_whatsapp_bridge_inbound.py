"""Persist idempotent WhatsApp inbound event metadata.

Message text and credentials are deliberately not persisted in this table.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "wa_bridge_inbound"
down_revision = ("pw_change_req", "t20261220testotp")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sofra_whatsapp_inbound_events",
        sa.Column("event_id", sa.String(length=200), primary_key=True),
        sa.Column("sender_ref", sa.String(length=128), nullable=False),
        sa.Column("message_type", sa.String(length=16), nullable=False),
        sa.Column("body_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "message_type IN ('text', 'image', 'audio', 'video', 'document', 'other')",
            name="ck_sofra_whatsapp_inbound_type",
        ),
        schema="sofra_core",
    )
    op.create_index(
        "ix_sofra_whatsapp_inbound_received_at",
        "sofra_whatsapp_inbound_events",
        ["received_at"],
        schema="sofra_core",
    )


def downgrade() -> None:
    op.drop_index(
        "ix_sofra_whatsapp_inbound_received_at",
        table_name="sofra_whatsapp_inbound_events",
        schema="sofra_core",
    )
    op.drop_table("sofra_whatsapp_inbound_events", schema="sofra_core")
