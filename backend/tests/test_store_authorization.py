"""Store authorization mechanism tests for the seeded permission matrix."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.identity import Permission, Role, User
from app.models.stores import (
    Store,
    StoreMembership,
    StoreRole,
    StoreRolePermission,
)
from app.services.authorization import (
    AuthorizationDenied,
    has_store_permission,
    require_store_permission,
)
from app.services.password import hash_password
from app.services.sessions import create_session_and_refresh


@pytest.fixture
def db_session(test_engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def roles(db_session: Session) -> dict[str, Role]:
    result = {}
    for key in ("customer", "courier", "admin"):
        role = db_session.scalar(select(Role).where(Role.key == key))
        if role is None:
            role = Role(key=key, name=key.title())
            db_session.add(role)
            db_session.flush()
        result[key] = role
    return result


def _user(session: Session, phone: str, role_id: uuid.UUID) -> User:
    user = User(
        phone_e164=phone,
        password_hash=hash_password("correct-horse-battery-staple"),
        role_id=role_id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _store_with_role(
    session: Session, *, key: str = "owner"
) -> tuple[Store, StoreRole]:
    store = Store(name=f"Store {uuid.uuid4().hex[:8]}")
    session.add(store)
    session.flush()
    role = StoreRole(store_id=store.id, key=key, name=key.title())
    session.add(role)
    session.flush()
    return store, role


def _link(session: Session, role: StoreRole, permission: Permission) -> None:
    session.add(StoreRolePermission(store_role_id=role.id, permission_id=permission.id))
    session.flush()


def _grant(session: Session, role: StoreRole, *keys: str) -> None:
    for key in keys:
        permission = session.scalar(select(Permission).where(Permission.key == key))
        if permission is None:
            permission = Permission(key=key)
            session.add(permission)
            session.flush()
        _link(session, role, permission)


def test_suspended_membership_denies_but_account_stays_usable(
    db_session: Session, roles: dict[str, Role]
) -> None:
    user = _user(db_session, "+962790000301", roles["customer"].id)
    store, role = _store_with_role(db_session)
    _grant(db_session, role, "orders.read")
    membership = StoreMembership(
        store_id=store.id, user_id=user.id, store_role_id=role.id, status="active"
    )
    db_session.add(membership)
    db_session.flush()
    assert has_store_permission(db_session, user.id, store.id, "orders.read")

    membership.status = "suspended"
    db_session.flush()
    assert not has_store_permission(db_session, user.id, store.id, "orders.read")

    # M11-9: membership suspension never disables the account itself —
    # the user can still hold a valid refresh session.
    refresh_session, raw_token = create_session_and_refresh(db_session, user)
    assert raw_token and refresh_session.revoked_at is None


def test_inactive_role_or_store_or_permission_denies(
    db_session: Session, roles: dict[str, Role]
) -> None:
    user = _user(db_session, "+962790000302", roles["customer"].id)
    store, role = _store_with_role(db_session)
    permission = db_session.scalar(
        select(Permission).where(Permission.key == "orders.read")
    )
    assert permission is not None
    _link(db_session, role, permission)
    db_session.add(
        StoreMembership(store_id=store.id, user_id=user.id, store_role_id=role.id)
    )
    db_session.flush()
    assert has_store_permission(db_session, user.id, store.id, "orders.read")

    role.is_active = False
    db_session.flush()
    assert not has_store_permission(db_session, user.id, store.id, "orders.read")
    role.is_active = True

    store.is_active = False
    db_session.flush()
    assert not has_store_permission(db_session, user.id, store.id, "orders.read")
    store.is_active = True

    permission.is_active = False
    db_session.flush()
    assert not has_store_permission(db_session, user.id, store.id, "orders.read")
    permission.is_active = True
    assert has_store_permission(db_session, user.id, store.id, "orders.read")


def test_two_memberships_do_not_leak_permissions(
    db_session: Session, roles: dict[str, Role]
) -> None:
    user = _user(db_session, "+962790000303", roles["customer"].id)
    store_a, owner_a = _store_with_role(db_session, key="owner")
    store_b, staff_b = _store_with_role(db_session, key="menu_staff")
    permission = db_session.scalar(
        select(Permission).where(Permission.key == "orders.read")
    )
    assert permission is not None
    _link(db_session, owner_a, permission)
    db_session.add_all(
        [
            StoreMembership(
                store_id=store_a.id, user_id=user.id, store_role_id=owner_a.id
            ),
            StoreMembership(
                store_id=store_b.id, user_id=user.id, store_role_id=staff_b.id
            ),
        ]
    )
    db_session.flush()
    # Permission granted only through store A's role: no leakage to store B.
    assert has_store_permission(db_session, user.id, store_a.id, "orders.read")
    assert not has_store_permission(db_session, user.id, store_b.id, "orders.read")
    with pytest.raises(AuthorizationDenied):
        require_store_permission(db_session, user, store_b.id, "orders.read")


def test_admin_bypasses_store_permission_but_customer_cannot(
    db_session: Session, roles: dict[str, Role]
) -> None:
    admin = _user(db_session, "+962790000304", roles["admin"].id)
    customer = _user(db_session, "+962790000305", roles["customer"].id)
    store, _ = _store_with_role(db_session)
    require_store_permission(db_session, admin, store.id, "orders.read")
    with pytest.raises(AuthorizationDenied):
        require_store_permission(db_session, customer, store.id, "orders.read")
