"""Seed the approved store permission catalogue and role grants.

Phase C approval (matrix in ``app/services/store_permissions.py``): ten
permission keys and the grants for owner / manager / order_staff / menu_staff.
``memberships.manage`` is created but never granted to a store role.

Idempotent and non-destructive:
* ``ON CONFLICT (key) DO NOTHING`` for permissions (deterministic uuid5 ids);
* only *missing* grants are inserted for existing stores/roles;
* nothing is deleted or overwritten, so deliberately customised grants survive.

The runtime provisioning path for stores created after this migration is
``app.services.store_provisioning.provision_store_roles``.

Revision ID: c20261112perm
Revises: c20261111invotp
"""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from alembic import context, op

revision = "c20261112perm"
down_revision = "c20261111invotp"
branch_labels = None
depends_on = None

_NAMESPACE = uuid.UUID("6f1c2f5e-6b0b-4f5a-9d1e-2b5a7c9e8f10")

PERMISSIONS: dict[str, str] = {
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

ROLE_GRANTS: dict[str, tuple[str, ...]] = {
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


def _permission_id(key: str) -> str:
    return str(uuid.uuid5(_NAMESPACE, f"sofra-permission:{key}"))


def _execute_seed(sql: str, params: dict[str, str | int]) -> None:
    """Run a seed statement online or render literals for offline SQL.

    Offline Alembic connections return ``None`` from ``execute()`` and render
    bound parameters as ``NULL``. Inline literals are safe here because every
    value comes from the constant catalogues in this migration.
    """
    statement = sa.text(sql)
    if context.is_offline_mode():
        for name, value in params.items():
            statement = statement.bindparams(
                sa.bindparam(name, value, literal_execute=True)
            )
        op.execute(statement)
    else:
        op.get_bind().execute(statement, params)


def upgrade() -> None:
    for key, description in PERMISSIONS.items():
        _execute_seed(
            "INSERT INTO permissions (id, key, description, is_active) "
            "VALUES (:id, :key, :description, true) "
            "ON CONFLICT (key) DO NOTHING",
            {"id": _permission_id(key), "key": key, "description": description},
        )

    # Grant only what is missing for roles that already exist. New stores are
    # provisioned by the application service, not by re-running this migration.
    for role_key, permission_keys in ROLE_GRANTS.items():
        for permission_key in permission_keys:
            _execute_seed(
                "INSERT INTO store_role_permissions (store_role_id, permission_id) "
                "SELECT sr.id, p.id FROM store_roles sr "
                "JOIN permissions p ON p.key = :permission_key "
                "WHERE sr.key = :role_key "
                "ON CONFLICT DO NOTHING",
                {"role_key": role_key, "permission_key": permission_key},
            )


def downgrade() -> None:
    # The same permission keys/grants are shared with Phase D and may have
    # existed before this seed. Ownership cannot be inferred safely at
    # downgrade time; retain catalogue data rather than cascade-delete grants.
    pass
