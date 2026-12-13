"""Idempotent store provisioning (M5).

Every store must own exactly four roles (owner, manager, order_staff,
menu_staff) and the approved permission grants for each of them, including the
least-privilege finance grants. This service
is safe to call any number of times and for stores that were created before the
permission catalogue existed:

* roles are created with ``ON CONFLICT DO NOTHING`` (unique ``store_id, key``);
* only *missing* grants are inserted — an operator may deliberately add extra
  grants to a role, and provisioning must never delete or replace them;
* no rows are deleted anywhere.

The seed migration covers stores that exist at migration time; this service is
the provisioning path for stores created afterwards (Phase D store creation must
call it inside the same transaction).
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.identity import Permission
from app.models.stores import Store, StoreRole, StoreRolePermission
from app.services.finance.permissions import (
    FINANCE_PERMISSIONS,
    FINANCE_ROLE_PERMISSION_MATRIX,
)
from app.services.store_permissions import (
    PERMISSION_CATALOG,
    ROLE_PERMISSION_MATRIX,
    STORE_ROLE_KEYS,
    STORE_ROLE_NAMES,
)


class ProvisioningError(RuntimeError):
    pass


def _required_permission_ids(session: Session) -> dict[str, uuid.UUID]:
    """Map all required keys -> permission id, refusing a partial seed."""
    required = set(PERMISSION_CATALOG) | set(FINANCE_PERMISSIONS)
    rows = session.execute(
        select(Permission.key, Permission.id).where(
            Permission.key.in_(sorted(required))
        )
    ).all()
    by_key = {key: permission_id for key, permission_id in rows}
    missing = sorted(required - set(by_key))
    if missing:
        raise ProvisioningError(
            "The permission catalogue is not seeded; missing: " + ", ".join(missing)
        )
    return by_key


def provision_store_roles(
    session: Session, store_id: uuid.UUID
) -> dict[str, StoreRole]:
    """Ensure the four roles and their approved grants exist for ``store_id``.

    Returns the roles keyed by role key. Raises :class:`ProvisioningError` when
    the store does not exist or the catalogue has not been seeded.
    """
    store = session.scalar(select(Store).where(Store.id == store_id).with_for_update())
    if store is None:
        raise ProvisioningError("Store does not exist.")

    permission_ids = _required_permission_ids(session)

    roles: dict[str, StoreRole] = {}
    for role_key in STORE_ROLE_KEYS:
        session.execute(
            insert(StoreRole)
            .values(
                id=uuid.uuid4(),
                store_id=store_id,
                key=role_key,
                name=STORE_ROLE_NAMES[role_key],
            )
            .on_conflict_do_nothing(index_elements=["store_id", "key"])
        )
        role = session.scalar(
            select(StoreRole).where(
                StoreRole.store_id == store_id, StoreRole.key == role_key
            )
        )
        if role is None:  # pragma: no cover - defensive
            raise ProvisioningError(f"Store role {role_key} could not be created.")
        roles[role_key] = role

    for role_key, role in roles.items():
        granted = (
            ROLE_PERMISSION_MATRIX[role_key] | FINANCE_ROLE_PERMISSION_MATRIX[role_key]
        )
        for permission_key in sorted(granted):
            session.execute(
                insert(StoreRolePermission)
                .values(
                    store_role_id=role.id,
                    permission_id=permission_ids[permission_key],
                )
                .on_conflict_do_nothing(
                    index_elements=["store_role_id", "permission_id"]
                )
            )
    session.flush()
    return roles


def provision_all_stores(session: Session) -> int:
    """Provision every store that exists (used by scripts/maintenance)."""
    store_ids = list(session.scalars(select(Store.id).order_by(Store.id)))
    for store_id in store_ids:
        provision_store_roles(session, store_id)
    return len(store_ids)
