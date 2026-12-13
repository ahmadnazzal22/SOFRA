"""Authorization surface checks for guarded routes and store permissions."""

from __future__ import annotations

import uuid
from collections.abc import Generator
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user, get_current_user, get_staff_or_admin_user
from app.api.routes.admin import (
    list_store_memberships,
    list_store_roles,
    set_store_role_permissions,
)
from app.api.routes.admin import router as admin_router
from app.api.routes.assistant import router as assistant_router
from app.api.routes.auth import router as auth_router
from app.api.routes.orders import router as orders_router
from app.models.identity import Permission, Role, User
from app.models.stores import (
    Store,
    StoreMembership,
    StoreRole,
    StoreRolePermission,
)
from app.schemas.auth import PermissionAssignmentRequest
from app.services.password import hash_password

PASSWORD = "correct-horse-battery-staple"


def _dependency_calls(route) -> list:
    return [dependency.call for dependency in route.dependant.dependencies]


def test_every_admin_route_requires_the_admin_dependency() -> None:
    assert admin_router.routes, "the admin surface must not be empty"
    # Most admin routes require a global admin. The staff-management reads and
    # writes accept staff OR admin through get_staff_or_admin_user, which is
    # the approved staff portal dependency; their handlers additionally refuse
    # a staff actor trying to grant the admin role (global_roles.can_assign_role).
    guardrails = {get_admin_user, get_staff_or_admin_user}
    for route in admin_router.routes:
        calls = _dependency_calls(route)
        assert any(g in calls for g in guardrails), route.path


def test_protected_auth_routes_require_an_authenticated_user() -> None:
    paths = {"/auth/me", "/auth/logout-all"}
    seen = set()
    for route in auth_router.routes:
        if route.path in paths:
            seen.add(route.path)
            assert get_current_user in _dependency_calls(route), route.path
    assert seen == paths


def test_membership_mutations_are_admin_only() -> None:
    membership_routes = [
        route for route in admin_router.routes if "membership" in route.path
    ]
    assert membership_routes
    for route in membership_routes:
        assert get_admin_user in _dependency_calls(route), route.path


def test_store_staff_reads_are_scoped_and_exclude_inactive_roles(
    db_session: Session,
) -> None:
    admin = _admin(db_session)
    store_a = Store(name="Staff Store A")
    store_b = Store(name="Staff Store B")
    db_session.add_all([store_a, store_b])
    db_session.flush()
    owner_a = StoreRole(store_id=store_a.id, key="owner", name="Owner")
    manager_a = StoreRole(store_id=store_a.id, key="manager", name="Manager")
    inactive_a = StoreRole(
        store_id=store_a.id,
        key="menu_staff",
        name="Menu Staff",
        is_active=False,
    )
    owner_b = StoreRole(store_id=store_b.id, key="owner", name="Owner")
    db_session.add_all([owner_a, manager_a, inactive_a, owner_b])
    db_session.flush()

    user_a = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash=hash_password(PASSWORD),
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    user_b = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash=hash_password(PASSWORD),
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    db_session.add_all([user_a, user_b])
    db_session.flush()
    db_session.add_all(
        [
            StoreMembership(
                store_id=store_a.id,
                user_id=user_a.id,
                store_role_id=owner_a.id,
            ),
            StoreMembership(
                store_id=store_b.id,
                user_id=user_b.id,
                store_role_id=owner_b.id,
            ),
        ]
    )
    db_session.flush()

    roles = list_store_roles(store_a.id, admin, db_session)
    memberships = list_store_memberships(store_a.id, admin, db_session)

    assert {role.key for role in roles} == {"owner", "manager"}
    assert len(memberships) == 1
    assert memberships[0].phone_e164 == user_a.phone_e164
    assert memberships[0].store_role_key == "owner"


def test_order_and_assistant_routes_require_authentication() -> None:
    for route in [*orders_router.routes, *assistant_router.routes]:
        assert get_current_user in _dependency_calls(route), route.path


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


def _admin(session: Session) -> User:
    role = session.scalar(select(Role).where(Role.key == "admin"))
    if role is None:
        role = Role(key="admin", name="Admin")
        session.add(role)
        session.flush()
    user = User(
        phone_e164=f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash=hash_password(PASSWORD),
        role_id=role.id,
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


def _store_role_and_permissions(
    session: Session,
) -> tuple[StoreRole, Permission, Permission]:
    store = Store(name=f"Store {uuid.uuid4().hex[:8]}")
    session.add(store)
    session.flush()
    role = StoreRole(store_id=store.id, key="owner", name="Owner")
    orders = Permission(key=f"orders.read.{uuid.uuid4().hex[:6]}")
    memberships = session.scalar(
        select(Permission).where(Permission.key == "memberships.manage")
    )
    if memberships is None:
        memberships = Permission(key="memberships.manage")
    session.add_all([role, orders, memberships])
    session.flush()
    return role, orders, memberships


def test_membership_permission_cannot_be_granted_to_a_store_role(
    db_session: Session,
) -> None:
    admin = _admin(db_session)
    role, _orders, memberships = _store_role_and_permissions(db_session)

    with pytest.raises(HTTPException) as error:
        set_store_role_permissions(
            role.id,
            PermissionAssignmentRequest(permission_ids=[memberships.id]),
            admin,
            db_session,
        )
    assert error.value.status_code == 422
    assert (
        db_session.scalar(
            select(StoreRolePermission.store_role_id).where(
                StoreRolePermission.store_role_id == role.id
            )
        )
        is None
    )


def test_regular_store_permission_can_still_be_granted(db_session: Session) -> None:
    admin = _admin(db_session)
    role, orders, _memberships = _store_role_and_permissions(db_session)

    result = set_store_role_permissions(
        role.id,
        PermissionAssignmentRequest(permission_ids=[orders.id]),
        admin,
        db_session,
    )
    assert result == {"assigned_permissions": 1}
