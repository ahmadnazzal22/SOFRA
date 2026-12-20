"""Store-scoped authorization helpers for the Restaurant Partner API.

Every partner endpoint must prove, for the *specific* store or branch in the
URL, that:

1. the caller has an **active membership** in the owning store, and
2. the membership's role grants the **required permission**.

The helpers here are deliberately store-scoped: they never resolve a resource by
id alone and never fall back to a global role. ``admin`` bypass is the single
documented exception and matches the shared authorization service.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.identity import Permission, User
from app.models.stores import (
    Store,
    StoreMembership,
    StoreRole,
    StoreRolePermission,
)
from app.services.authorization import AuthorizationDenied


def is_admin(user: User) -> bool:
    return user.global_role is not None and user.global_role.key == "admin"


def accessible_store_ids(session: Session, user: User) -> list[uuid.UUID]:
    """Return the ids of stores the user may access as a partner.

    Admins see every active store; everyone else sees only stores where they
    hold an active membership and the store and role are active.
    """
    if is_admin(user):
        return list(
            session.scalars(
                select(Store.id).where(Store.is_active.is_(True)).order_by(Store.name)
            )
        )
    return list(
        session.scalars(
            select(Store.id)
            .join(StoreMembership, StoreMembership.store_id == Store.id)
            .join(StoreRole, StoreRole.id == StoreMembership.store_role_id)
            .where(
                StoreMembership.user_id == user.id,
                StoreMembership.status == "active",
                Store.is_active.is_(True),
                StoreRole.is_active.is_(True),
            )
            .order_by(Store.name)
        )
    )


def active_membership(
    session: Session, user_id: uuid.UUID, store_id: uuid.UUID
) -> StoreMembership | None:
    return session.scalar(
        select(StoreMembership)
        .join(StoreRole, StoreRole.id == StoreMembership.store_role_id)
        .where(
            StoreMembership.user_id == user_id,
            StoreMembership.store_id == store_id,
            StoreMembership.status == "active",
            StoreRole.is_active.is_(True),
        )
    )


def effective_permission_keys(
    session: Session, user: User, store_id: uuid.UUID
) -> set[str]:
    """Return the caller's effective permission keys for ``store_id``.

    Admins receive the full active permission catalogue; members receive the
    keys granted to their active role. An empty set means no access.
    """
    if is_admin(user):
        return set(
            session.scalars(
                select(Permission.key).where(Permission.is_active.is_(True))
            )
        )
    membership = active_membership(session, user.id, store_id)
    if membership is None:
        return set()
    return set(
        session.scalars(
            select(Permission.key)
            .join(
                StoreRolePermission,
                StoreRolePermission.permission_id == Permission.id,
            )
            .where(
                StoreRolePermission.store_role_id == membership.store_role_id,
                Permission.is_active.is_(True),
            )
        )
    )


def require_partner_store(session: Session, user: User, store_id: uuid.UUID) -> Store:
    """Return the store, enforcing active access; raise ``AuthorizationDenied``.

    A store that does not exist is *not* distinguished from one the caller
    cannot access, so the router can answer 404 for both without leaking
    existence (IDOR-safe).
    """
    store = session.scalar(select(Store).where(Store.id == store_id))
    if store is None or not store.is_active:
        raise AuthorizationDenied("Store is unavailable.")
    if is_admin(user):
        return store
    if active_membership(session, user.id, store_id) is None:
        raise AuthorizationDenied("Store is unavailable.")
    return store
