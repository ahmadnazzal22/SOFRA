"""Add immutable, source-attributed staging for restaurant catalog imports.

Revision ID: d20261111src
Revises: d20261111catalog
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "d20261111src"
down_revision = "d20261111catalog"
branch_labels = None
depends_on = None

_TABLES = (
    "source_catalog_items",
    "source_menus",
    "source_restaurants",
    "source_import_batches",
)


def upgrade() -> None:
    op.execute(
        'ALTER TABLE branch_opening_hours ADD COLUMN IF NOT EXISTS source VARCHAR(64) DEFAULT \'operator\' NOT NULL'
    )
    op.execute(
        'ALTER TABLE branch_opening_hours ADD COLUMN IF NOT EXISTS verification_status VARCHAR(16) DEFAULT \'proposed\' NOT NULL'
    )
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'ck_branch_opening_hours_verification_status'
                  AND conrelid = 'branch_opening_hours'::regclass
            ) THEN
                ALTER TABLE branch_opening_hours
                ADD CONSTRAINT ck_branch_opening_hours_verification_status
                CHECK (verification_status IN ('proposed', 'confirmed', 'rejected'));
            END IF;
        END $$;
    """)
    op.create_table(
        "source_import_batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_id", sa.String(length=64), nullable=False),
        sa.Column("source_path", sa.String(length=512), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("source_content", sa.Text(), nullable=False),
        sa.Column("parser_version", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("restaurant_count", sa.Integer(), nullable=False),
        sa.Column("menu_count", sa.Integer(), nullable=False),
        sa.Column("item_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "source_id",
            "source_sha256",
            "parser_version",
            name="uq_source_import_batch_version",
        ),
        if_not_exists=True,
    )
    op.create_table(
        "source_restaurants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("source_line", sa.Integer(), nullable=False),
        sa.Column("source_name", sa.String(length=512), nullable=False),
        sa.Column("review_flags", sa.JSON(), nullable=False),
        sa.Column(
            "review_status",
            sa.String(length=24),
            server_default="needs_review",
            nullable=False,
        ),
        sa.Column("hours_proposal_type", sa.String(length=32), nullable=True),
        sa.Column(
            "hours_proposal_status",
            sa.String(length=16),
            server_default="not_proposed",
            nullable=False,
        ),
        sa.Column("hours_proposal_source", sa.String(length=64), nullable=True),
        sa.Column("hours_proposal", sa.JSON(), nullable=True),
        sa.CheckConstraint(
            "hours_proposal_status IN ('not_proposed', 'proposed')",
            name="ck_source_restaurants_hours_proposal_status",
        ),
        sa.CheckConstraint(
            "review_status = 'needs_review'",
            name="ck_source_restaurants_review_status",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["source_import_batches.id"],
            name="fk_source_restaurants_batch",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "batch_id", "source_line", name="uq_source_restaurant_batch_line"
        ),
        sa.UniqueConstraint("batch_id", "id", name="uq_source_restaurant_batch_id"),
        if_not_exists=True,
    )
    op.create_table(
        "source_menus",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.Uuid(), nullable=False),
        sa.Column("source_line", sa.Integer(), nullable=False),
        sa.Column("source_name", sa.String(length=512), nullable=False),
        sa.Column(
            "review_status",
            sa.String(length=24),
            server_default="needs_review",
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["source_import_batches.id"],
            name="fk_source_menus_batch",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id", "restaurant_id"],
            ["source_restaurants.batch_id", "source_restaurants.id"],
            name="fk_source_menus_restaurant",
            ondelete="RESTRICT",
        ),
sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "batch_id", "source_line", name="uq_source_menu_batch_line"
        ),
        sa.UniqueConstraint("batch_id", "id", name="uq_source_menu_batch_id"),
        if_not_exists=True,
    )
    op.create_table(
        "source_catalog_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.Uuid(), nullable=False),
        sa.Column("menu_id", sa.Uuid(), nullable=True),
        sa.Column("source_line", sa.Integer(), nullable=False),
        sa.Column("source_end_line", sa.Integer(), nullable=False),
        sa.Column("source_label", sa.String(length=512), nullable=True),
        sa.Column("source_body", sa.Text(), nullable=False),
        sa.Column("source_raw", sa.Text(), nullable=False),
        sa.Column("source_record_sha256", sa.String(length=64), nullable=False),
        sa.Column("price_amount", sa.Numeric(precision=10, scale=3), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("price_source_text", sa.String(length=512), nullable=True),
        sa.Column("price_parse_status", sa.String(length=16), nullable=False),
        sa.Column(
            "review_status",
            sa.String(length=24),
            server_default="needs_review",
            nullable=False,
        ),
        sa.Column("review_flags", sa.JSON(), nullable=False),
        sa.CheckConstraint(
            "price_parse_status IN ('parsed', 'missing', 'invalid')",
            name="ck_source_items_price_parse_status",
        ),
        sa.CheckConstraint(
            "(price_parse_status = 'parsed' AND price_amount > 0 AND currency = 'JOD') "
            "OR (price_parse_status <> 'parsed' AND price_amount IS NULL "
            "AND currency IS NULL)",
            name="ck_source_items_price_value_consistency",
        ),
        sa.CheckConstraint(
            "review_status IN ('needs_review', 'incomplete')",
            name="ck_source_items_review_status",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["source_import_batches.id"],
            name="fk_source_items_batch",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id", "restaurant_id"],
            ["source_restaurants.batch_id", "source_restaurants.id"],
            name="fk_source_items_restaurant",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id", "menu_id"],
            ["source_menus.batch_id", "source_menus.id"],
            name="fk_source_menus_menu",
            ondelete="RESTRICT",
        ),
sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "batch_id", "source_line", name="uq_source_item_batch_line"
        ),
        if_not_exists=True,
    )


def downgrade() -> None:
    has_opening_hours = False
    if not context.is_offline_mode():
        connection = op.get_bind()
        for table in _TABLES:
            has_data = connection.scalar(
                sa.select(sa.literal(1))
                .select_from(sa.table(table, sa.column("id")))
                .limit(1)
            )
            if has_data:
                raise RuntimeError(
                    f"Refusing to drop non-empty {table}; "
                    "source records must be preserved."
                )
        has_opening_hours = connection.scalar(
            sa.text("SELECT EXISTS (SELECT 1 FROM branch_opening_hours LIMIT 1)")
        )
    if has_opening_hours:
        raise RuntimeError(
            "Refusing to remove opening-hours verification metadata from existing rows."
        )
    for table in _TABLES:
        op.drop_table(table)
    op.drop_constraint(
        "ck_branch_opening_hours_verification_status",
        "branch_opening_hours",
        type_="check",
    )
    op.drop_column("branch_opening_hours", "verification_status")
    op.drop_column("branch_opening_hours", "source")
