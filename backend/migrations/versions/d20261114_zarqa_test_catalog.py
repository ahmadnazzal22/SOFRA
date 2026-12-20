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
    for table, columns in _COLUMNS.items():
        for column in columns:
            op.add_column(table, column)

    op.create_check_constraint(
        "ck_branches_data_verification_status",
        "branches",
        "data_verification_status IN ('unverified', 'test_fixture', 'verified')",
    )
    op.create_check_constraint(
        "ck_branches_test_service_status",
        "branches",
        "test_service_status IN ('unknown', 'open', 'closed', 'unavailable')",
    )
    op.create_check_constraint(
        "ck_branches_test_retirement_scope",
        "branches",
        "NOT test_data_retired OR is_test_data",
    )
    op.create_check_constraint(
        "ck_branches_delivery_radius_positive",
        "branches",
        "delivery_radius_m IS NULL OR delivery_radius_m > 0",
    )
    op.create_check_constraint(
        "ck_branches_delivery_fee_nonnegative",
        "branches",
        "delivery_fee IS NULL OR delivery_fee >= 0",
    )
    for table, constraints in _UNIQUE_CONSTRAINTS.items():
        for constraint in constraints:
            op.create_unique_constraint(constraint, table, ["test_data_key"])

    op.create_foreign_key(
        "fk_brands_source_restaurant",
        "brands",
        "source_restaurants",
        ["source_restaurant_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_menus_source_menu",
        "menus",
        "source_menus",
        ["source_menu_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    for table in ("items", "branch_items"):
        op.create_foreign_key(
            f"fk_{table}_source_item",
            table,
            "source_catalog_items",
            ["source_item_id"],
            ["id"],
            ondelete="RESTRICT",
        )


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
