"""Add auditable test-catalog metadata and branch delivery fixtures.

Revision ID: d20261114zrq
Revises: d20261111src
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import context, op

revision = "d20261114zrq"
down_revision = "d20261111src"
branch_labels = None
depends_on = None


_COLUMNS: dict[str, tuple[sa.Column, ...]] = {
    "stores": (sa.Column("test_data_key", sa.String(length=128), nullable=True),),
    "brands": (
        sa.Column(
            "is_test_data",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("test_data_key", sa.String(length=128), nullable=True),
        sa.Column("source_restaurant_id", sa.Uuid(), nullable=True),
    ),
    "branches": (
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column("district", sa.String(length=120), nullable=True),
        sa.Column("contact_label", sa.String(length=80), nullable=True),
        sa.Column(
            "is_test_data",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "test_data_retired",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("test_data_key", sa.String(length=128), nullable=True),
        sa.Column(
            "data_verification_status",
            sa.String(length=24),
            server_default="unverified",
            nullable=False,
        ),
        sa.Column("location_source", sa.String(length=64), nullable=True),
        sa.Column(
            "test_service_status",
            sa.String(length=16),
            server_default="unknown",
            nullable=False,
        ),
        sa.Column("delivery_radius_m", sa.Integer(), nullable=True),
        sa.Column("delivery_fee", sa.Numeric(10, 3), nullable=True),
        sa.Column("delivery_policy_source", sa.String(length=64), nullable=True),
    ),
    "menus": (
        sa.Column("test_data_key", sa.String(length=128), nullable=True),
        sa.Column("source_menu_id", sa.Uuid(), nullable=True),
    ),
    "categories": (
        sa.Column("test_data_key", sa.String(length=128), nullable=True),
        sa.Column("classification_source", sa.String(length=64), nullable=True),
    ),
    "items": (
        sa.Column("test_data_key", sa.String(length=128), nullable=True),
        sa.Column("source_item_id", sa.Uuid(), nullable=True),
    ),
    "branch_items": (
        sa.Column("test_data_key", sa.String(length=128), nullable=True),
        sa.Column("source_item_id", sa.Uuid(), nullable=True),
    ),
}

_UNIQUE_CONSTRAINTS = {
    "stores": ("uq_stores_test_data_key",),
    "brands": ("uq_brands_test_data_key",),
    "branches": ("uq_branches_test_data_key",),
    "menus": ("uq_menus_test_data_key",),
    "categories": ("uq_categories_test_data_key",),
    "items": ("uq_items_test_data_key",),
    "branch_items": ("uq_branch_items_test_data_key",),
}


def upgrade() -> None:
    _col_sql = {
        "stores": [
            "ADD COLUMN IF NOT EXISTS test_data_key VARCHAR(128)",
        ],
        "brands": [
            "ADD COLUMN IF NOT EXISTS is_test_data BOOLEAN DEFAULT false NOT NULL",
            "ADD COLUMN IF NOT EXISTS test_data_key VARCHAR(128)",
            "ADD COLUMN IF NOT EXISTS source_restaurant_id UUID",
        ],
        "branches": [
            "ADD COLUMN IF NOT EXISTS city VARCHAR(120)",
            "ADD COLUMN IF NOT EXISTS district VARCHAR(120)",
            "ADD COLUMN IF NOT EXISTS contact_label VARCHAR(80)",
            "ADD COLUMN IF NOT EXISTS is_test_data BOOLEAN DEFAULT false NOT NULL",
            "ADD COLUMN IF NOT EXISTS test_data_retired BOOLEAN DEFAULT false NOT NULL",
            "ADD COLUMN IF NOT EXISTS test_data_key VARCHAR(128)",
            "ADD COLUMN IF NOT EXISTS data_verification_status VARCHAR(24) DEFAULT 'unverified' NOT NULL",
            "ADD COLUMN IF NOT EXISTS location_source VARCHAR(64)",
            "ADD COLUMN IF NOT EXISTS test_service_status VARCHAR(16) DEFAULT 'unknown' NOT NULL",
            "ADD COLUMN IF NOT EXISTS delivery_radius_m INTEGER",
            "ADD COLUMN IF NOT EXISTS delivery_fee NUMERIC(10, 3)",
            "ADD COLUMN IF NOT EXISTS delivery_policy_source VARCHAR(64)",
        ],
        "menus": [
            "ADD COLUMN IF NOT EXISTS test_data_key VARCHAR(128)",
            "ADD COLUMN IF NOT EXISTS source_menu_id UUID",
        ],
        "categories": [
            "ADD COLUMN IF NOT EXISTS test_data_key VARCHAR(128)",
            "ADD COLUMN IF NOT EXISTS classification_source VARCHAR(64)",
        ],
        "items": [
            "ADD COLUMN IF NOT EXISTS test_data_key VARCHAR(128)",
            "ADD COLUMN IF NOT EXISTS source_item_id UUID",
        ],
        "branch_items": [
            "ADD COLUMN IF NOT EXISTS test_data_key VARCHAR(128)",
            "ADD COLUMN IF NOT EXISTS source_item_id UUID",
        ],
    }
    _column_sql: list[str] = [
        f"ALTER TABLE {table} {sql}"
        for table, sql_list in _col_sql.items()
        for sql in sql_list
    ]
    for statement in _column_sql:
        op.execute(statement)

    _checks = [
        ("ck_branches_data_verification_status", "branches", "data_verification_status IN ('unverified', 'test_fixture', 'verified')"),
        ("ck_branches_test_service_status", "branches", "test_service_status IN ('unknown', 'open', 'closed', 'unavailable')"),
        ("ck_branches_test_retirement_scope", "branches", "NOT test_data_retired OR is_test_data"),
        ("ck_branches_delivery_radius_positive", "branches", "delivery_radius_m IS NULL OR delivery_radius_m > 0"),
        ("ck_branches_delivery_fee_nonnegative", "branches", "delivery_fee IS NULL OR delivery_fee >= 0"),
    ]
    _check_sql: list[str] = [
        f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = '{name}' AND conrelid = '{table}'::regclass
                ) THEN
                    ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({cond});
                END IF;
            END $$;
        """
        for name, table, cond in _checks
    ]
    for statement in _check_sql:
        op.execute(statement)

    _uniques = [
        ("stores", "uq_stores_test_data_key"),
        ("brands", "uq_brands_test_data_key"),
        ("branches", "uq_branches_test_data_key"),
        ("menus", "uq_menus_test_data_key"),
        ("categories", "uq_categories_test_data_key"),
        ("items", "uq_items_test_data_key"),
        ("branch_items", "uq_branch_items_test_data_key"),
    ]
    _unique_sql: list[str] = [
        f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_indexes
                    WHERE indexname = '{name}'
                ) THEN
                    ALTER TABLE {table} ADD CONSTRAINT {name} UNIQUE (test_data_key);
                END IF;
            END $$;
        """
        for table, name in _uniques
    ]
    for statement in _unique_sql:
        op.execute(statement)

    _fks = [
        ("fk_brands_source_restaurant", "brands", "source_restaurants", ["source_restaurant_id"], ["id"]),
        ("fk_menus_source_menu", "menus", "source_menus", ["source_menu_id"], ["id"]),
        ("fk_items_source_item", "items", "source_catalog_items", ["source_item_id"], ["id"]),
        ("fk_branch_items_source_item", "branch_items", "source_catalog_items", ["source_item_id"], ["id"]),
    ]
    _fk_sql: list[str] = [
        f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1 FROM pg_constraint
                    WHERE conname = '{name}' AND conrelid = '{table}'::regclass
                ) THEN
                    ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({', '.join(cols)}) REFERENCES {ref_table} ({', '.join(ref_cols)}) ON DELETE RESTRICT;
                END IF;
            END $$;
        """
        for name, table, ref_table, cols, ref_cols in _fks
    ]
    for statement in _fk_sql:
        op.execute(statement)


def downgrade() -> None:
    populated_columns = {
        "stores": ("test_data_key IS NOT NULL",),
        "brands": (
            "is_test_data IS TRUE",
            "test_data_key IS NOT NULL",
            "source_restaurant_id IS NOT NULL",
        ),
        "branches": (
            "city IS NOT NULL",
            "district IS NOT NULL",
            "contact_label IS NOT NULL",
            "is_test_data IS TRUE",
            "test_data_retired IS TRUE",
            "test_data_key IS NOT NULL",
            "data_verification_status <> 'unverified'",
            "location_source IS NOT NULL",
            "test_service_status <> 'unknown'",
            "delivery_radius_m IS NOT NULL",
            "delivery_fee IS NOT NULL",
            "delivery_policy_source IS NOT NULL",
        ),
        "menus": ("test_data_key IS NOT NULL", "source_menu_id IS NOT NULL"),
        "categories": (
            "test_data_key IS NOT NULL",
            "classification_source IS NOT NULL",
        ),
        "items": ("test_data_key IS NOT NULL", "source_item_id IS NOT NULL"),
        "branch_items": ("test_data_key IS NOT NULL", "source_item_id IS NOT NULL"),
    }
    if not context.is_offline_mode():
        connection = op.get_bind()
        for table, conditions in populated_columns.items():
            if connection.scalar(
                sa.select(sa.literal(1))
                .select_from(sa.table(table, sa.column("id")))
                .where(sa.or_(*(sa.text(condition) for condition in conditions)))
                .limit(1)
            ):
                raise RuntimeError(
                    f"Refusing to remove populated test-catalog columns from {table}."
                )

    for table in ("items", "branch_items"):
        op.drop_constraint(f"fk_{table}_source_item", table, type_="foreignkey")
    op.drop_constraint(
        "fk_menus_source_menu", "menus", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_brands_source_restaurant", "brands", type_="foreignkey"
    )
    for table, constraints in _UNIQUE_CONSTRAINTS.items():
        for constraint in constraints:
            op.drop_constraint(constraint, table, type_="unique")
    for constraint in (
        "ck_branches_delivery_fee_nonnegative",
        "ck_branches_delivery_radius_positive",
        "ck_branches_test_retirement_scope",
        "ck_branches_test_service_status",
        "ck_branches_data_verification_status",
    ):
        op.drop_constraint(constraint, "branches", type_="check")
    for table, columns in reversed(tuple(_COLUMNS.items())):
        for column in reversed(columns):
            op.drop_column(table, column.name)
