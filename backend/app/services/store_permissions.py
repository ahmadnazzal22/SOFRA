"""Approved store permission catalogue and role matrix (M5).

This module is the **single source of truth in code** for the Phase C approved
matrix. The seed migration carries a literal snapshot of the same data (so a
deployed migration can never change under the application's feet); the test
suite asserts the two agree, which turns any future drift into a failing test.

Approved matrix (Phase C closure request):

    | Permission            | Owner | Manager | Order Staff | Menu Staff |
    |-----------------------|:-----:|:-------:|:-----------:|:----------:|
    | orders.read           |   x   |    x    |      x      |            |
    | orders.manage         |   x   |    x    |      x      |            |
    | menu.read             |   x   |    x    |             |      x     |
    | menu.manage           |   x   |    x    |             |      x     |
    | store.profile.read    |   x   |    x    |      x      |      x     |
    | store.profile.manage  |   x   |    x    |             |            |
    | staff.read            |   x   |    x    |             |            |
    | reports.read          |   x   |    x    |             |            |
    | store.settings.manage |   x   |         |             |            |
    | memberships.manage    |       |         |             |            |

Membership/role administration belongs to SOFRA administration only: no store
role may hold ``memberships.manage`` (also enforced by the admin API).
"""

from __future__ import annotations

STORE_ROLE_KEYS: tuple[str, ...] = ("owner", "manager", "order_staff", "menu_staff")

STORE_ROLE_NAMES: dict[str, str] = {
    "owner": "Owner",
    "manager": "Manager",
    "order_staff": "Order Staff",
    "menu_staff": "Menu Staff",
}

PERMISSION_CATALOG: dict[str, str] = {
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

ROLE_PERMISSION_MATRIX: dict[str, frozenset[str]] = {
    "owner": frozenset(
        {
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
        }
    ),
    "manager": frozenset(
        {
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
        }
    ),
    "order_staff": frozenset({"orders.read", "orders.manage", "store.profile.read"}),
    "menu_staff": frozenset({"menu.read", "menu.manage", "store.profile.read"}),
}

# Never granted to a store role, by policy.
SOFRA_ONLY_PERMISSIONS: frozenset[str] = frozenset({"memberships.manage"})


def permissions_for_role(role_key: str) -> frozenset[str]:
    """Return the approved keys for a store role (empty for unknown keys)."""
    return ROLE_PERMISSION_MATRIX.get(role_key, frozenset())


def validate_matrix() -> None:
    """Fail fast if the matrix references unknown keys or violates decisions."""
    catalog_keys = set(STORE_ROLE_KEYS)
    for role_key in ROLE_PERMISSION_MATRIX:
        if role_key not in catalog_keys:
            raise RuntimeError(f"Unknown store role in matrix: {role_key}")
    for key in STORE_ROLE_KEYS:
        assigned = ROLE_PERMISSION_MATRIX.get(key, frozenset())
        unknown = assigned - set(PERMISSION_CATALOG)
        if unknown:
            raise RuntimeError(f"Unknown permissions for {key}: {sorted(unknown)}")
        forbidden = assigned & SOFRA_ONLY_PERMISSIONS
        if forbidden:
            raise RuntimeError(
                f"{key} must not receive SOFRA-only permissions: {sorted(forbidden)}"
            )


validate_matrix()
