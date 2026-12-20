from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalog import Branch, Brand, BrandMembership, BrandMembershipBranch
from app.models.identity import Permission, User
from app.models.stores import Store, StoreMembership, StoreRole, StoreRolePermission
from app.services.store_permissions import permissions_for_role


class AuthorizationDenied(PermissionError):
    pass


def require_global_role(user: User, role_key: str) -> None:
    if user.global_role is None or user.global_role.key != role_key:
        raise AuthorizationDenied("Insufficient permissions.")


def require_admin(user: User) -> None:
    require_global_role(user, "admin")


def require_staff_or_admin(user: User) -> None:
    key = user.global_role.key if user.global_role is not None else None
    if key not in {"staff", "admin"}:
        raise AuthorizationDenied("Insufficient permissions.")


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


def has_brand_permission(
    session: Session,
    user_id: uuid.UUID,
    brand_id: uuid.UUID,
    permission_key: str,
    *,
    branch_id: uuid.UUID | None = None,
) -> bool:
    """Check an explicit brand-scoped membership.

    The role key is resolved through the approved store permission matrix, so a
    brand membership can never invent a permission. An empty branch scope covers
    every branch of the brand; a non-empty scope limits the check to those
    branches. ``branch_id`` is required for branch-scoped decisions.
    """
    membership = session.execute(
        select(BrandMembership.id, BrandMembership.role_key)
        .join(Brand, Brand.id == BrandMembership.brand_id)
        .where(
            BrandMembership.brand_id == brand_id,
            BrandMembership.user_id == user_id,
            BrandMembership.status == "active",
            # A deactivated or rejected brand stops authorizing immediately,
            # exactly like an inactive store does for store memberships.
            Brand.is_active.is_(True),
            Brand.review_status == "approved",
        )
    ).one_or_none()
    if membership is None:
        return False
    membership_id, role_key = membership
    if permission_key not in permissions_for_role(role_key):
        return False
    scoped_branch_ids = set(
        session.scalars(
            select(BrandMembershipBranch.branch_id).where(
                BrandMembershipBranch.brand_membership_id == membership_id
            )
        ).all()
    )
    if not scoped_branch_ids or branch_id is None:
        # Brand-level checks are scope-agnostic; list endpoints narrow their own
        # result set to the membership's scoped branches.
        return True
    return branch_id in scoped_branch_ids


def require_brand_permission(
    session: Session,
    user: User,
    brand_id: uuid.UUID,
    permission_key: str,
    *,
    branch_id: uuid.UUID | None = None,
) -> None:
    if user.global_role is not None and user.global_role.key == "admin":
        return
    if not has_brand_permission(
        session, user.id, brand_id, permission_key, branch_id=branch_id
    ):
        raise AuthorizationDenied("Insufficient permissions.")


def require_branch_permission(
    session: Session, user: User, branch_id: uuid.UUID, permission_key: str
) -> None:
    """Authorize a branch action through either scope.

    A grant comes from the branch's own store membership **or** from an explicit
    brand membership for that branch's brand. Brand scope is evaluated per
    branch, so a brand membership can never leak into a sibling branch that
    belongs to a different brand of the same store.
    """
    if user.global_role is not None and user.global_role.key == "admin":
        return
    scope = session.execute(
        select(Branch.store_id, Branch.brand_id, Store.is_active)
        .join(Store, Store.id == Branch.store_id)
        .where(Branch.id == branch_id)
    ).one_or_none()
    if scope is None:
        raise AuthorizationDenied("Branch not found.")
    store_id, brand_id, store_is_active = scope
    if not store_is_active:
        raise AuthorizationDenied("Insufficient permissions.")
    if has_store_permission(session, user.id, store_id, permission_key):
        return
    if has_brand_permission(
        session, user.id, brand_id, permission_key, branch_id=branch_id
    ):
        return
    raise AuthorizationDenied("Insufficient permissions.")
