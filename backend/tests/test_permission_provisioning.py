"""M5 — permission catalogue seed and idempotent store provisioning.

The base matrix is approved (Phase C closure request); finance keys are seeded
and granted by the finance migration with a separate least-privilege matrix.
These tests prove:

* the database contains exactly the approved base plus finance catalogue;
* a store gets the four roles and exactly the approved base and finance grants;
* provisioning is idempotent (re-running never duplicates roles or grants);
* custom grants an operator added are never deleted or replaced;
* ``memberships.manage`` is never granted to a store role.
"""

from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.models.identity import AdminPermissionGrant, Permission
from app.models.stores import Store, StoreRole, StoreRolePermission
from app.services.finance.permissions import (
    FINANCE_PERMISSIONS,
    FINANCE_ROLE_PERMISSION_MATRIX,
)
from app.services.store_permissions import (
    PERMISSION_CATALOG,
    ROLE_PERMISSION_MATRIX,
    SOFRA_ONLY_PERMISSIONS,
    STORE_ROLE_KEYS,
    STORE_ROLE_NAMES,
)
from app.services.store_provisioning import (
    ProvisioningError,
    provision_all_stores,
    provision_store_roles,
)


@pytest.fixture
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


# The phone-reveal key is an approved admin-level key, not a store permission:
# it is seeded for explicit per-admin grants and granted to nobody by default.
ADMIN_ONLY_PERMISSIONS = {"admin.users.phone.reveal"}
REQUIRED_PERMISSIONS = (
    set(PERMISSION_CATALOG) | set(FINANCE_PERMISSIONS) | ADMIN_ONLY_PERMISSIONS
)


def _expected_grants(role_key: str) -> set[str]:
    return set(ROLE_PERMISSION_MATRIX[role_key]) | set(
        FINANCE_ROLE_PERMISSION_MATRIX[role_key]
    )


def _granted_keys(session: Session, role_id: uuid.UUID) -> set[str]:
    return set(
        session.scalars(
            select(Permission.key)
            .join(
                StoreRolePermission, StoreRolePermission.permission_id == Permission.id
            )
            .where(StoreRolePermission.store_role_id == role_id)
        )
    )


def _new_store(session: Session) -> Store:
    store = Store(name=f"Store {uuid.uuid4().hex[:8]}")
    session.add(store)
    session.flush()
    return store


def test_catalogue_is_seeded_exactly_as_approved(db_session: Session) -> None:
    seeded = set(db_session.scalars(select(Permission.key)))
    assert seeded == REQUIRED_PERMISSIONS


def test_membership_permission_exists_but_is_granted_to_nobody(
    db_session: Session,
) -> None:
    permission = db_session.scalar(
        select(Permission).where(Permission.key == "memberships.manage")
    )
    assert permission is not None
    assert permission.is_active is True
    assert SOFRA_ONLY_PERMISSIONS == {"memberships.manage"}
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(StoreRolePermission)
            .where(StoreRolePermission.permission_id == permission.id)
        )
        == 0
    )


def test_phone_reveal_permission_is_seeded_but_granted_to_nobody(
    db_session: Session,
) -> None:
    permission = db_session.scalar(
        select(Permission).where(Permission.key == "admin.users.phone.reveal")
    )
    assert permission is not None
    assert permission.is_active is True
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(StoreRolePermission)
            .where(StoreRolePermission.permission_id == permission.id)
        )
        == 0
    )
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(AdminPermissionGrant)
            .where(AdminPermissionGrant.permission_id == permission.id)
        )
        == 0
    )


def test_provisioning_creates_four_roles_with_the_approved_grants(
    db_session: Session,
) -> None:
    store = _new_store(db_session)
    roles = provision_store_roles(db_session, store.id)

    assert set(roles) == set(STORE_ROLE_KEYS)
    for key, role in roles.items():
        assert role.store_id == store.id
        assert role.name == STORE_ROLE_NAMES[key]
        assert role.is_active is True
        assert _granted_keys(db_session, role.id) == _expected_grants(key)

    # No store role may hold a SOFRA-only permission.
    for role in roles.values():
        assert not (_granted_keys(db_session, role.id) & SOFRA_ONLY_PERMISSIONS)


def test_provisioning_is_idempotent(db_session: Session) -> None:
    store = _new_store(db_session)
    first = provision_store_roles(db_session, store.id)
    second = provision_store_roles(db_session, store.id)

    assert {key: role.id for key, role in first.items()} == {
        key: role.id for key, role in second.items()
    }
    # Exactly four roles, never duplicated.
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(StoreRole)
            .where(StoreRole.store_id == store.id)
        )
        == 4
    )
    for role in second.values():
        expected = len(_expected_grants(role.key))
        assert _granted_keys(db_session, role.id) == _expected_grants(role.key)
        assert (
            db_session.scalar(
                select(func.count())
                .select_from(StoreRolePermission)
                .where(StoreRolePermission.store_role_id == role.id)
            )
            == expected
        )


def test_provisioning_preserves_custom_grants(db_session: Session) -> None:
    store = _new_store(db_session)
    roles = provision_store_roles(db_session, store.id)

    custom = Permission(key=f"custom.report.{uuid.uuid4().hex[:6]}")
    db_session.add(custom)
    db_session.flush()
    db_session.add(
        StoreRolePermission(store_role_id=roles["owner"].id, permission_id=custom.id)
    )
    db_session.flush()

    provision_store_roles(db_session, store.id)
    granted = _granted_keys(db_session, roles["owner"].id)
    assert custom.key in granted
    assert granted - {custom.key} == _expected_grants("owner")


def test_provisioning_rejects_a_missing_store(db_session: Session) -> None:
    with pytest.raises(ProvisioningError, match="Store does not exist"):
        provision_store_roles(db_session, uuid.uuid4())


def test_provision_all_stores_covers_existing_and_new_stores(
    db_session: Session,
) -> None:
    first = _new_store(db_session)
    second = _new_store(db_session)
    count = provision_all_stores(db_session)
    assert count >= 2
    for store in (first, second):
        assert (
            db_session.scalar(
                select(func.count())
                .select_from(StoreRole)
                .where(StoreRole.store_id == store.id)
            )
            == 4
        )
