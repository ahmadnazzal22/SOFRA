"""Add the Phase D catalog and the store permissions it uses.

This migration branches from the existing invitation/OTP schema so Phase D
does not require the deferred audit and admin-MFA migrations. The permission
seed is idempotent with the separate Phase C permission migration.
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import context, op
from geoalchemy2 import Geometry

revision = "d20261111catalog"
down_revision = "c20261111invotp"
branch_labels = None
depends_on = None

_PERMISSION_NAMESPACE = uuid.UUID("6f1c2f5e-6b0b-4f5a-9d1e-2b5a7c9e8f10")
_PERMISSIONS: dict[str, str] = {
    "orders.read": "View store orders",
    "orders.manage": "Create and update store orders",
    "menu.read": "View the store menu",
    "menu.manage": "Create, update and remove menu items",
    "store.profile.read": "View store profile data",
    "store.profile.manage": "Edit store profile data",
    "staff.read": "View store staff memberships",
    "reports.read": "View store reports",
    "store.settings.manage": "Manage store-level settings",
    "promotions.read": "View promotions and campaign performance",
    "promotions.manage": "Create, edit, schedule and pause promotions",
    "delivery.pricing.read": "View delivery pricing policies and zones",
    "delivery.pricing.manage": "Configure delivery pricing policies and zones",
    "memberships.manage": (
        "Manage store memberships and roles — SOFRA administration only"
    ),
}
_ROLE_GRANTS: dict[str, tuple[str, ...]] = {
    "owner": (
        "orders.read",
        "orders.manage",
        "menu.read",
        "menu.manage",
        "store.profile.read",
        "store.profile.manage",
        "staff.read",
        "reports.read",
        "store.settings.manage",
        "promotions.read",
        "promotions.manage",
        "delivery.pricing.read",
        "delivery.pricing.manage",
    ),
    "manager": (
        "orders.read",
        "orders.manage",
        "menu.read",
        "menu.manage",
        "store.profile.read",
        "store.profile.manage",
        "staff.read",
        "reports.read",
        "promotions.read",
        "promotions.manage",
        "delivery.pricing.read",
    ),
    "order_staff": ("orders.read", "orders.manage", "store.profile.read"),
    "menu_staff": ("menu.read", "menu.manage", "store.profile.read"),
}

_TABLES = (
    "branch_items",
    "items",
    "categories",
    "menus",
    "branch_opening_hours",
    "branches",
    "brands",
)


def _permission_id(key: str) -> str:
    return str(uuid.uuid5(_PERMISSION_NAMESPACE, f"sofra-permission:{key}"))


def _sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS postgis")

    op.create_table(
        "brands",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("logo_url", sa.String(length=2048), nullable=True),
        sa.Column(
            "review_status",
            sa.String(length=24),
            server_default="draft",
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), server_default=sa.false(), nullable=False),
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
        sa.CheckConstraint(
            "review_status IN ('draft', 'pending_review', 'approved', 'rejected')",
            name="ck_brands_review_status",
        ),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_table(
        "branches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("brand_id", sa.Uuid(), nullable=False),
        sa.Column("store_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("address", sa.String(length=512), nullable=True),
        sa.Column("timezone_name", sa.String(length=64), nullable=False),
        sa.Column(
            "location",
            Geometry(geometry_type="POINT", srid=4326, spatial_index=False),
            nullable=True,
        ),
        sa.Column(
            "review_status",
            sa.String(length=24),
            server_default="draft",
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
        sa.CheckConstraint(
            "review_status IN ('draft', 'pending_review', 'approved', 'rejected')",
            name="ck_branches_review_status",
        ),
        sa.ForeignKeyConstraint(["brand_id"], ["brands.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("store_id", name="uq_branches_store_id"),
        if_not_exists=True,
    )
    op.execute(
        'CREATE INDEX IF NOT EXISTS ix_branches_location_gist ON branches USING gist (location)'
    )
    op.create_table(
        "branch_opening_hours",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("day_of_week", sa.Integer(), nullable=False),
        sa.Column("opens_at", sa.Time(), nullable=False),
        sa.Column("closes_at", sa.Time(), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.CheckConstraint(
            "day_of_week BETWEEN 0 AND 6", name="ck_branch_opening_hours_day"
        ),
        sa.CheckConstraint(
            "opens_at <> closes_at", name="ck_branch_opening_hours_time_range"
        ),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "branch_id",
            "day_of_week",
            "opens_at",
            name="uq_branch_opening_hours_interval",
        ),
        if_not_exists=True,
    )
    op.create_table(
        "menus",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=512), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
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
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("branch_id", "name", name="uq_menus_branch_name"),
        if_not_exists=True,
    )
    op.create_table(
        "categories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("menu_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=512), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.ForeignKeyConstraint(["menu_id"], ["menus.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_table(
        "items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("category_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("image_url", sa.String(length=2048), nullable=True),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.ForeignKeyConstraint(
            ["category_id"], ["categories.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        if_not_exists=True,
    )
    op.create_table(
        "branch_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("branch_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("price", sa.Numeric(precision=10, scale=3), nullable=False),
        sa.Column(
            "currency", sa.String(length=3), server_default="JOD", nullable=False
        ),
        sa.Column(
            "is_available", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("price > 0", name="ck_branch_items_price_positive"),
        sa.CheckConstraint("currency ~ '^[A-Z]{3}$'", name="ck_branch_items_currency"),
        sa.ForeignKeyConstraint(["branch_id"], ["branches.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("branch_id", "item_id", name="uq_branch_items_branch_item"),
        if_not_exists=True,
    )

    for key, description in _PERMISSIONS.items():
        op.execute(
            "INSERT INTO permissions (id, key, description, is_active) "
            f"VALUES ('{_permission_id(key)}', {_sql_string(key)}, "
            f"{_sql_string(description)}, true) "
            "ON CONFLICT (key) DO NOTHING"
        )
    for role_key, permission_keys in _ROLE_GRANTS.items():
        for permission_key in permission_keys:
            op.execute(
                "INSERT INTO store_role_permissions (store_role_id, permission_id) "
                "SELECT sr.id, p.id FROM store_roles sr "
                f"JOIN permissions p ON p.key = {_sql_string(permission_key)} "
                f"WHERE sr.key = {_sql_string(role_key)} "
                "ON CONFLICT DO NOTHING"
            )


def downgrade() -> None:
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
                    "catalog data must be preserved."
                )
    op.drop_table("branch_items")
    op.drop_table("items")
    op.drop_table("categories")
    op.drop_table("menus")
    op.drop_table("branch_opening_hours")
    op.drop_index("ix_branches_location_gist", table_name="branches")
    op.drop_table("branches")
    op.drop_table("brands")
