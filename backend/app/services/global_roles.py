"""Single source of truth for global roles and their permissions.

Roles:
- customer: shop and order as customer.
- courier: courier app only (username login path).
- staff: ordinary SOFRA employee. Can use the admin console read/write
  operational views, but never admin-only actions.
- admin: full SOFRA administrator (MFA required).

The matrix is enforced in authorization helpers and in the admin routes.
Admin-only capabilities are listed in ADMIN_ONLY_PERMISSIONS and are never
granted to staff.
"""

from __future__ import annotations

GLOBAL_ROLE_KEYS: tuple[str, ...] = ("customer", "courier", "staff", "admin")

GLOBAL_ROLE_NAMES: dict[str, str] = {
    "customer": "Customer",
    "courier": "Courier",
    "staff": "Staff",
    "admin": "Admin",
}

GLOBAL_PERMISSION_CATALOG: dict[str, str] = {
    "catalog.read": "View published catalog data",
    "orders.read": "View own orders",
    "orders.manage": "Create and manage own orders",
    "courier.board.read": "View courier board",
    "courier.board.manage": "Accept and update assigned deliveries",
    "console.read": "View SOFRA console operational pages",
    "console.users.read": "View users in the console",
    "console.users.manage": "Create and edit courier/staff accounts in the console",
    "console.users.reset_password": "Reset user passwords in the console",
    "console.orders.read": "View orders in the console",
    "console.flags.manage": "Manage feature flags",
    "console.finance.read": "View finance console pages",
    "console.finance.manage": "Manage finance entries and settlements",
    "admin.users.manage": "Full administrator user management",
    "admin.permissions.manage": "Grant permissions and manage memberships",
    "admin.roles.manage": "Change global roles, including to admin",
    "admin.flags.manage": "Full administrator flag control",
    "admin.audit.read": "Read full audit log",
    "admin.phone_reveal": "Reveal phone numbers after explicit grant",
    "admin.mfa.credentials": "Manage MFA credentials",
}

GLOBAL_ROLE_PERMISSION_MATRIX: dict[str, frozenset[str]] = {
    "customer": frozenset(
        {
            "catalog.read",
            "orders.read",
            "orders.manage",
        }
    ),
    "courier": frozenset(
        {
            "catalog.read",
            "courier.board.read",
            "courier.board.manage",
        }
    ),
    "staff": frozenset(
        {
            "catalog.read",
            "console.read",
            "console.users.read",
            "console.users.manage",
            "console.users.reset_password",
            "console.orders.read",
        }
    ),
    "admin": frozenset(GLOBAL_PERMISSION_CATALOG.keys()),
}

ADMIN_ONLY_PERMISSIONS: frozenset[str] = frozenset(
    p for p in GLOBAL_PERMISSION_CATALOG if p.startswith("admin.")
)

# Roles that an actor with console.users.manage may create.
# Only a full admin (admin.roles.manage) may create an admin account.
CREATABLE_ROLES_FOR_STAFF: frozenset[str] = frozenset({"courier", "staff"})
CREATABLE_ROLES_FOR_ADMIN: frozenset[str] = frozenset({"courier", "staff", "admin"})

# Roles that a staff actor may assign in an update. Never admin.
ASSIGNABLE_ROLES_FOR_STAFF: frozenset[str] = frozenset({"courier", "staff"})
ASSIGNABLE_ROLES_FOR_ADMIN: frozenset[str] = frozenset(
    {"courier", "staff", "admin", "customer"}
)


def role_key_of(user) -> str | None:
    role = getattr(user, "global_role", None)
    if role is None:
        return None
    return getattr(role, "key", None)


def permissions_for_global_role(role_key: str | None) -> frozenset[str]:
    if role_key is None:
        return frozenset()
    return GLOBAL_ROLE_PERMISSION_MATRIX.get(role_key, frozenset())


def has_global_permission(user, permission_key: str) -> bool:
    return permission_key in permissions_for_global_role(role_key_of(user))


def is_admin(user) -> bool:
    return role_key_of(user) == "admin"


def is_staff(user) -> bool:
    return role_key_of(user) == "staff"


def is_courier(user) -> bool:
    return role_key_of(user) == "courier"


def can_manage_console_users(user) -> bool:
    return has_global_permission(user, "console.users.manage") or is_admin(user)


def can_assign_role(actor, target_role_key: str) -> bool:
    """Whether actor may set target_role_key on any account."""
    if is_admin(actor):
        return target_role_key in ASSIGNABLE_ROLES_FOR_ADMIN
    if has_global_permission(actor, "console.users.manage"):
        return target_role_key in ASSIGNABLE_ROLES_FOR_STAFF
    return False


def validate_global_matrix() -> None:
    for role_key, perms in GLOBAL_ROLE_PERMISSION_MATRIX.items():
        unknown = perms - set(GLOBAL_PERMISSION_CATALOG)
        if unknown:
            raise RuntimeError(f"Unknown global permissions for {role_key}: {sorted(unknown)}")
    for key in ADMIN_ONLY_PERMISSIONS:
        if key in permissions_for_global_role("staff"):
            raise RuntimeError(f"staff must not receive admin-only permission {key}")
        if key in permissions_for_global_role("courier"):
            raise RuntimeError(f"courier must not receive admin-only permission {key}")
        if key in permissions_for_global_role("customer"):
            raise RuntimeError(f"customer must not receive admin-only permission {key}")


validate_global_matrix()
