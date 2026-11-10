from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.identity import Permission, User
from app.models.stores import Store, StoreMembership, StoreRole, StoreRolePermission


class AuthorizationDenied(PermissionError):
    pass


def require_global_role(user: User, role_key: str) -> None:
    if user.global_role is None or user.global_role.key != role_key:
        raise AuthorizationDenied("Insufficient permissions.")


def require_admin(user: User) -> None:
    require_global_role(user, "admin")


def has_store_permission(
    session: Session, user_id: uuid.UUID, store_id: uuid.UUID, permission_key: str
) -> bool:
    query = (
        select(StoreMembership.id)
        .join(Store, Store.id == StoreMembership.store_id)
        .join(StoreRole, StoreRole.id == StoreMembership.store_role_id)
        .join(StoreRolePermission, StoreRolePermission.store_role_id == StoreRole.id)
        .join(Permission, Permission.id == StoreRolePermission.permission_id)
        .where(
            StoreMembership.user_id == user_id,
            StoreMembership.store_id == store_id,
            StoreMembership.status == "active",
            Store.is_active.is_(True),
            StoreRole.is_active.is_(True),
            Permission.is_active.is_(True),
            Permission.key == permission_key,
        )
    )
    return session.scalar(query.limit(1)) is not None


def require_store_permission(
    session: Session, user: User, store_id: uuid.UUID, permission_key: str
) -> None:
    if user.global_role is not None and user.global_role.key == "admin":
        return
    if not has_store_permission(session, user.id, store_id, permission_key):
        raise AuthorizationDenied("Insufficient permissions.")
