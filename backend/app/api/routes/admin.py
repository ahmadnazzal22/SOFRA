from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.deps import get_admin_user
from app.db.session import get_db
from app.models.authentication import AccountInvitation, RefreshSession
from app.models.identity import Permission, Role, User
from app.models.stores import StoreMembership, StoreRole, StoreRolePermission
from app.schemas.auth import (
    AdminPasswordResetRequest,
    AdminPasswordResetResponse,
    AdminUserCreateRequest,
    AdminUserResponse,
    InvitationCreateRequest,
    InvitationListItem,
    InvitationResponse,
    MembershipCreateRequest,
    MembershipResponse,
    MembershipUpdateRequest,
    PermissionAssignmentRequest,
    UserStatusRequest,
)
from app.services.audit import record_event
from app.services.auth import reset_admin_password
from app.services.invitations import cancel_invitation, create_invitation
from app.services.password import hash_password
from app.services.sessions import revoke_all_sessions

router = APIRouter(prefix="/admin", tags=["administration"])


@router.post("/invitations", response_model=InvitationResponse, status_code=201)
def create_invitation_route(
    body: InvitationCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> InvitationResponse:
    if body.store_id is not None:
        role = session.scalar(
            select(StoreRole).where(
                StoreRole.id == body.store_role_id,
                StoreRole.store_id == body.store_id,
                StoreRole.is_active.is_(True),
            )
        )
        if role is None:
            raise HTTPException(status_code=404, detail="Store role not found.")
    try:
        invitation, raw_token = create_invitation(
            session,
            inviter_id=admin.id,
            phone=body.phone,
            global_role_key=body.global_role_key,
            store_id=body.store_id,
            store_role_id=body.store_role_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail="Invalid invitation target."
        ) from exc
    return InvitationResponse(
        id=invitation.id,
        token=raw_token,
        phone_e164=invitation.phone_e164,
        expires_at=invitation.expires_at,
    )


@router.post(
    "/users", response_model=AdminUserResponse, status_code=status.HTTP_201_CREATED
)
def create_staff_user(
    body: AdminUserCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> AdminUserResponse:
    username = body.username.strip().lower()
    email = body.email.strip().lower()
    existing = session.scalar(select(User).where(func.lower(User.username) == username))
    if existing is not None:
        raise HTTPException(status_code=409, detail="Username is already taken.")
    if session.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise HTTPException(status_code=409, detail="Email is already taken.")
    role = session.scalar(select(Role).where(Role.key == body.role_key))
    if role is None:
        raise HTTPException(status_code=404, detail="Role is not configured.")
    try:
        password_hash = hash_password(body.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid password.") from exc
    user = User(
        username=username,
        email=email,
        password_hash=password_hash,
        role_id=role.id,
        status="active",
        full_name=body.full_name,
    )
    session.add(user)
    session.flush()
    if body.store_id is not None or body.store_role_id is not None:
        if body.store_id is None or body.store_role_id is None:
            raise HTTPException(
                status_code=422,
                detail="Store membership requires both store and store role.",
            )
        store_role = session.scalar(
            select(StoreRole).where(
                StoreRole.id == body.store_role_id,
                StoreRole.store_id == body.store_id,
                StoreRole.is_active.is_(True),
            )
        )
        if store_role is None:
            raise HTTPException(status_code=404, detail="Store role not found.")
        session.add(
            StoreMembership(
                store_id=body.store_id,
                user_id=user.id,
                store_role_id=store_role.id,
                status="active",
            )
        )
        session.flush()
    record_event(
        session,
        "admin.user.created",
        actor_user_id=admin.id,
        subject_user_id=user.id,
        details={"role_key": body.role_key, "username": username},
    )
    return AdminUserResponse(
        id=user.id,
        username=user.username,
        role_key=role.key,
        status=user.status,
    )


@router.post("/users/{user_id}/password", response_model=AdminPasswordResetResponse)
def reset_admin_user_password(
    user_id: uuid.UUID,
    body: AdminPasswordResetRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> AdminPasswordResetResponse:
    target = reset_admin_password(
        session,
        actor_user_id=admin.id,
        target_user_id=user_id,
        new_password=body.new_password,
    )
    sessions_revoked = session.scalar(
        select(func.count(RefreshSession.id)).where(
            RefreshSession.user_id == target.id,
            RefreshSession.revoked_at.is_not(None),
        )
    )
    return AdminPasswordResetResponse(
        id=target.id,
        username=target.username,
        status=target.status,
        sessions_revoked=sessions_revoked or 0,
    )


@router.get("/invitations", response_model=list[InvitationListItem])
def list_invitations(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[InvitationListItem]:
    del admin
    invitations = session.scalars(
        select(AccountInvitation)
        .order_by(AccountInvitation.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    return [
        InvitationListItem.model_validate(item, from_attributes=True)
        for item in invitations
    ]


@router.post("/invitations/{invitation_id}/cancel")
def cancel_invitation_route(
    invitation_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, bool]:
    cancelled = cancel_invitation(session, invitation_id, admin.id)
    if not cancelled:
        raise HTTPException(status_code=404, detail="Invitation is unavailable.")
    return {"cancelled": True}


@router.patch("/users/{user_id}/status")
def change_user_status(
    user_id: uuid.UUID,
    body: UserStatusRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, str]:
    user = session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    user.status = body.status
    revoked = 0
    if body.status != "active":
        revoked = revoke_all_sessions(session, user.id, f"account_{body.status}")
    record_event(
        session,
        "admin.user.status_changed",
        actor_user_id=admin.id,
        subject_user_id=user.id,
        details={"status": body.status, "sessions_revoked": revoked},
    )
    return {"user_id": str(user.id), "status": user.status}


@router.get("/users/{user_id}/memberships", response_model=list[MembershipResponse])
def list_user_memberships(
    user_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[MembershipResponse]:
    del admin
    memberships = session.scalars(
        select(StoreMembership)
        .where(StoreMembership.user_id == user_id)
        .order_by(StoreMembership.created_at.desc())
    )
    return [
        MembershipResponse.model_validate(row, from_attributes=True)
        for row in memberships
    ]


@router.post(
    "/stores/{store_id}/memberships",
    response_model=MembershipResponse,
    status_code=201,
)
def create_membership(
    store_id: uuid.UUID,
    body: MembershipCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> MembershipResponse:
    user = session.scalar(select(User).where(User.id == body.user_id))
    role = session.scalar(
        select(StoreRole).where(
            StoreRole.id == body.store_role_id,
            StoreRole.store_id == store_id,
            StoreRole.is_active.is_(True),
        )
    )
    if user is None or user.status != "active":
        raise HTTPException(status_code=404, detail="Eligible user not found.")
    if role is None:
        raise HTTPException(status_code=404, detail="Store role not found.")
    membership = StoreMembership(
        store_id=store_id,
        user_id=user.id,
        store_role_id=role.id,
        status="active",
    )
    session.add(membership)
    session.flush()
    record_event(
        session,
        "admin.membership.created",
        actor_user_id=admin.id,
        subject_user_id=user.id,
        details={"membership_id": str(membership.id), "store_id": str(store_id)},
    )
    return MembershipResponse.model_validate(membership, from_attributes=True)


@router.patch(
    "/stores/{store_id}/memberships/{membership_id}",
    response_model=MembershipResponse,
)
def update_membership(
    store_id: uuid.UUID,
    membership_id: uuid.UUID,
    body: MembershipUpdateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> MembershipResponse:
    membership = session.scalar(
        select(StoreMembership)
        .where(
            StoreMembership.id == membership_id,
            StoreMembership.store_id == store_id,
        )
        .with_for_update()
    )
    if membership is None:
        raise HTTPException(status_code=404, detail="Membership not found.")
    if body.store_role_id is not None:
        role = session.scalar(
            select(StoreRole).where(
                StoreRole.id == body.store_role_id,
                StoreRole.store_id == store_id,
                StoreRole.is_active.is_(True),
            )
        )
        if role is None:
            raise HTTPException(status_code=404, detail="Store role not found.")
        membership.store_role_id = role.id
    if body.status is not None:
        membership.status = body.status
    record_event(
        session,
        "admin.membership.updated",
        actor_user_id=admin.id,
        subject_user_id=membership.user_id,
        details={"membership_id": str(membership.id), "status": membership.status},
    )
    session.flush()
    return MembershipResponse.model_validate(membership, from_attributes=True)


@router.get("/permissions")
def list_permissions(
    admin: User = Depends(get_admin_user), session: Session = Depends(get_db)
) -> list[dict[str, object]]:
    del admin
    permissions = session.scalars(select(Permission).order_by(Permission.key))
    return [
        {
            "id": str(row.id),
            "key": row.key,
            "description": row.description,
            "is_active": row.is_active,
        }
        for row in permissions
    ]


@router.put("/store-roles/{role_id}/permissions")
def set_store_role_permissions(
    role_id: uuid.UUID,
    body: PermissionAssignmentRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, int]:
    role = session.scalar(
        select(StoreRole).where(StoreRole.id == role_id).with_for_update()
    )
    if role is None:
        raise HTTPException(status_code=404, detail="Store role not found.")
    permissions = (
        list(
            session.scalars(
                select(Permission).where(
                    Permission.id.in_(body.permission_ids),
                    Permission.is_active.is_(True),
                )
            )
        )
        if body.permission_ids
        else []
    )
    if len(permissions) != len(set(body.permission_ids)):
        raise HTTPException(
            status_code=422, detail="One or more permissions are unavailable."
        )
    session.execute(
        delete(StoreRolePermission).where(StoreRolePermission.store_role_id == role_id)
    )
    session.add_all(
        [
            StoreRolePermission(store_role_id=role_id, permission_id=item.id)
            for item in permissions
        ]
    )
    record_event(
        session,
        "admin.store_role.permissions_changed",
        actor_user_id=admin.id,
        details={"role_id": str(role_id), "permission_count": len(permissions)},
    )
    session.flush()
    return {"assigned_permissions": len(permissions)}
