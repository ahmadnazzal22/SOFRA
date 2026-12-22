from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import String, cast, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.deps import get_admin_user, get_staff_or_admin_user
from app.core.logging import redact_text
from app.db.session import get_db
from app.models.authentication import AccountInvitation, AuthAuditLog
from app.models.catalog import Branch, BrandMembership
from app.models.courier import CourierProfile
from app.models.identity import Permission, Role, User
from app.models.orders import Order
from app.models.stores import Store, StoreMembership, StoreRole, StoreRolePermission
from app.schemas.admin_dashboard import (
    AdminAuditLogItem,
    AdminAuditLogPage,
    AdminBrandMembershipItem,
    AdminOrderItem,
    AdminOrderPage,
    AdminStoreMembershipItem,
    AdminUserDetail,
    AdminUserItem,
    AdminUserPage,
    PasswordResetRequest,
    StaffCreateRequest,
    StaffUpdateRequest,
)
from app.schemas.auth import (
    InvitationCreateRequest,
    InvitationListItem,
    InvitationResponse,
    MembershipCreateRequest,
    MembershipResponse,
    MembershipUpdateRequest,
    PermissionAssignmentRequest,
    StoreMembershipAdminResponse,
    StoreRoleAdminResponse,
    UserStatusRequest,
)
from app.schemas.orders import OrderResponse, OrderStatus, OrderStatusUpdateRequest
from app.services.audit import record_event
from app.services.global_roles import can_assign_role, is_admin
from app.services.invitations import cancel_invitation, create_invitation
from app.services.orders import get_store_order, update_order_status
from app.services.password import hash_password
from app.services.phone import InvalidPhoneNumber, normalize_phone
from app.services.sessions import revoke_all_sessions

router = APIRouter(prefix="/admin", tags=["administration"])

# M5 decision: membership/role administration belongs to SOFRA administration
# only. These permission keys must never be attached to a store role, so the
# assignment endpoint refuses them before they can be delegated.
NON_ASSIGNABLE_STORE_PERMISSIONS = frozenset({"memberships.manage"})

# Audit readers expose only operational identifiers and safe status metadata.
# Free-form addresses, phone numbers and secrets stay out of the response even
# though the writer already rejects credential-bearing keys.
_AUDIT_DETAIL_ALLOWLIST = frozenset(
    {
        "brand_id",
        "branch_id",
        "store_id",
        "role_id",
        "permission_count",
        "membership_id",
        "invitation_id",
        "policy_id",
        "zone_id",
        "request_id",
        "session_id",
        "fields",
        "status",
        "review_status",
        "reason",
        "method",
        "channel",
        "purpose",
        "count",
        "failed_attempts",
        "expires_in_seconds",
        "sessions_revoked",
        "is_active",
    }
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _safe_audit_detail(key: str, value: object) -> object:
    # Allowlisted identifiers are structured values; the generic phone redactor
    # would otherwise mangle the digit groups inside a UUID. Only free-form
    # status text needs redaction.
    if key == "reason" and isinstance(value, str):
        return redact_text(value)
    return value


def _admin_user_item(user: User) -> AdminUserItem:
    return AdminUserItem(
        id=user.id,
        phone_e164=user.phone_e164,
        status=user.status,
        global_role=user.global_role.key if user.global_role is not None else None,
        phone_verified_at=user.phone_verified_at,
        created_at=user.created_at,
        username=getattr(user, "username", None),
        full_name=getattr(user, "full_name", None),
        email=getattr(user, "email", None),
    )


def _admin_order_conditions(
    search: str,
    status: OrderStatus | None,
    store_id: uuid.UUID | None,
) -> list:
    """Shared filters for the admin order page and its total count."""
    conditions = []
    if search:
        term = f"%{search}%"
        conditions.append(
            or_(
                cast(Order.id, String).ilike(term),
                User.phone_e164.ilike(term),
                Branch.name.ilike(term),
                Store.name.ilike(term),
            )
        )
    if status is not None:
        conditions.append(Order.status == status)
    if store_id is not None:
        conditions.append(Order.store_id == store_id)
    return conditions


def _admin_order_page_query():
    return (
        select(
            Order.id,
            Order.store_id,
            Order.branch_id,
            Order.customer_id,
            Order.status,
            Order.total,
            Order.currency,
            Order.created_at,
            User.phone_e164.label("customer_phone"),
            Branch.name.label("branch_name"),
            Store.name.label("store_name"),
        )
        .select_from(Order)
        .join(User, User.id == Order.customer_id)
        .join(Branch, Branch.id == Order.branch_id)
        .join(Store, Store.id == Order.store_id)
    )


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


@router.get("/invitations", response_model=list[InvitationListItem])
def list_invitations(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    store_id: uuid.UUID | None = None,
) -> list[InvitationListItem]:
    del admin
    statement = select(AccountInvitation)
    if store_id is not None:
        statement = statement.where(AccountInvitation.store_id == store_id)
    invitations = session.scalars(
        statement.order_by(AccountInvitation.created_at.desc())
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



def _normalize_username(value: str) -> str:
    name = (value or "").strip().lower()
    if len(name) < 3 or len(name) > 64:
        raise HTTPException(status_code=422, detail="Username must be 3-64 characters.")
    import re
    if not re.fullmatch(r"[a-z0-9._-]+", name):
        raise HTTPException(status_code=422, detail="Username may use letters, numbers, dot, underscore, dash.")
    return name


def _ensure_username_available(session: Session, username: str, *, exclude_user_id: uuid.UUID | None = None) -> None:
    q = select(User.id).where(func.lower(User.username) == username)
    if exclude_user_id is not None:
        q = q.where(User.id != exclude_user_id)
    if session.scalar(q) is not None:
        raise HTTPException(status_code=409, detail="Username is already used.")


def _ensure_phone_available(session: Session, phone: str, *, exclude_user_id: uuid.UUID | None = None) -> None:
    q = select(User.id).where(User.phone_e164 == phone)
    if exclude_user_id is not None:
        q = q.where(User.id != exclude_user_id)
    if session.scalar(q) is not None:
        raise HTTPException(status_code=409, detail="Phone number is already used.")



def _require_role_assignment(actor: User, target_role_key: str) -> None:
    """Staff may only assign courier/staff. Only admin may assign admin/customer."""
    if not can_assign_role(actor, target_role_key):
        raise HTTPException(
            status_code=403,
            detail="Only an administrator can assign this role.",
        )


def _require_not_self_role_change(actor: User, target_user_id, target_role_key: str) -> None:
    """No user may change their own global role (staff cannot promote itself; admin cannot demote itself via
    this path)."""
    if actor.id == target_user_id:
        raise HTTPException(
            status_code=403,
            detail="You cannot change your own role.",
        )


@router.post("/users", response_model=AdminUserDetail, status_code=201)
def create_staff_user(
    body: StaffCreateRequest,
    admin: User = Depends(get_staff_or_admin_user),
    session: Session = Depends(get_db),
) -> AdminUserDetail:
    _require_role_assignment(admin, body.global_role_key)
    try:
        phone = normalize_phone(body.phone)
    except InvalidPhoneNumber as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    username = _normalize_username(body.username)
    _ensure_username_available(session, username)
    _ensure_phone_available(session, phone)
    role = session.scalar(select(Role).where(Role.key == body.global_role_key))
    if role is None:
        raise HTTPException(status_code=503, detail="Requested role is not configured.")
    email = body.email.strip().lower() if body.email and body.email.strip() else None
    if email is not None:
        existing_email = session.scalar(select(User.id).where(User.email == email))
        if existing_email is not None:
            raise HTTPException(status_code=409, detail="Email is already used.")
    try:
        password_hash = hash_password(body.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    now = datetime.now(timezone.utc)
    user = User(
        phone_e164=phone,
        password_hash=password_hash,
        role_id=role.id,
        status=body.status,
        phone_verified_at=now if body.status == "active" else None,
        email=email,
        full_name=body.full_name.strip(),
        username=username,
        profile_completed=False,
        password_change_required=True,
    )
    session.add(user)
    try:
        session.flush()
        if body.global_role_key == "courier":
            session.add(CourierProfile(user_id=user.id, availability="offline", wallet_blocked=False))
            session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Username, phone, or email is already used.") from None
    record_event(
        session,
        "admin.user.created",
        actor_user_id=admin.id,
        subject_user_id=user.id,
        details={"role": body.global_role_key, "status": body.status, "method": "admin_create"},
    )
    session.flush()
    return get_admin_user_detail(user.id, admin=admin, session=session)


@router.patch("/users/{user_id}", response_model=AdminUserDetail)
def update_staff_user(
    user_id: uuid.UUID,
    body: StaffUpdateRequest,
    admin: User = Depends(get_staff_or_admin_user),
    session: Session = Depends(get_db),
) -> AdminUserDetail:
    user = session.scalar(select(User).where(User.id == user_id)
        .with_for_update().execution_options(populate_existing=True))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if not is_admin(admin) and user.global_role is not None and user.global_role.key == "admin":
        raise HTTPException(status_code=403, detail="Only an administrator can edit an administrator account.")
    changed = {}
    if body.full_name is not None:
        user.full_name = body.full_name.strip()
        changed["full_name"] = True
    if body.username is not None:
        username = _normalize_username(body.username)
        _ensure_username_available(session, username, exclude_user_id=user.id)
        user.username = username
        changed["username"] = True
    if body.phone is not None:
        try:
            phone = normalize_phone(body.phone)
        except InvalidPhoneNumber as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _ensure_phone_available(session, phone, exclude_user_id=user.id)
        user.phone_e164 = phone
        changed["phone"] = True
    if body.email is not None:
        email = body.email.strip().lower() if body.email.strip() else None
        if email is not None:
            existing = session.scalar(select(User.id).where(User.email == email, User.id != user.id))
            if existing is not None:
                raise HTTPException(status_code=409, detail="Email is already used.")
        user.email = email
        changed["email"] = True
    if body.global_role_key is not None:
        _require_not_self_role_change(admin, user.id, body.global_role_key)
        _require_role_assignment(admin, body.global_role_key)
        # Staff must not edit an existing admin account at all.
        if not is_admin(admin) and user.global_role is not None and user.global_role.key == "admin":
            raise HTTPException(status_code=403, detail="Only an administrator can edit an administrator account.")
        role = session.scalar(select(Role).where(Role.key == body.global_role_key))
        if role is None:
            raise HTTPException(status_code=503, detail="Requested role is not configured.")
        if user.global_role is not None and user.global_role.key == "admin" and body.global_role_key != "admin":
            admin_role_id = session.scalar(select(Role.id).where(Role.key == "admin"))
            if admin_role_id is not None:
                active_admins = list(session.scalars(select(User)
                    .where(User.role_id == admin_role_id, User.status == "active").order_by(User.id).with_for_update()))
                if [r.id for r in active_admins] == [user.id]:
                    raise HTTPException(status_code=409, detail="The last active administrator cannot be demoted.")
        user.role_id = role.id
        changed["global_role"] = body.global_role_key
        if body.global_role_key == "courier":
            existing_profile = session.scalar(select(CourierProfile).where(CourierProfile.user_id == user.id))
            if existing_profile is None:
                session.add(CourierProfile(user_id=user.id, availability="offline", wallet_blocked=False))
    if body.status is not None:
        if body.status != "active" and user.global_role is not None and user.global_role.key == "admin":
            admin_role_id = session.scalar(select(Role.id).where(Role.key == "admin"))
            if admin_role_id is not None:
                active_admins = list(session.scalars(select(User)
                    .where(User.role_id == admin_role_id, User.status == "active").order_by(User.id).with_for_update()))
                if [r.id for r in active_admins] == [user.id]:
                    raise HTTPException(status_code=409, detail="The last active administrator cannot be deactivated.")
        user.status = body.status
        changed["status"] = body.status
        if body.status != "active":
            revoke_all_sessions(session, user.id, f"account_{body.status}")
        elif user.phone_verified_at is None and user.email_verified_at is None:
            user.phone_verified_at = datetime.now(timezone.utc)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="Username, phone, or email is already used.") from None
    record_event(session, "admin.user.updated", actor_user_id=admin.id, subject_user_id=user.id,
        details={"fields": sorted(changed.keys())})
    session.flush()
    return get_admin_user_detail(user.id, admin=admin, session=session)


@router.post("/users/{user_id}/reset-password")
def reset_staff_password(
    user_id: uuid.UUID,
    body: PasswordResetRequest,
    admin: User = Depends(get_staff_or_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, bool]:
    user = session.scalar(select(User).where(User.id == user_id).with_for_update())
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if not is_admin(admin) and user.global_role is not None and user.global_role.key == "admin":
        raise HTTPException(status_code=403, detail="Only an administrator can reset an administrator password.")
    try:
        user.password_hash = hash_password(body.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    revoked = revoke_all_sessions(session, user.id, "admin_password_reset")
    record_event(session, "admin.user.password_reset", actor_user_id=admin.id, subject_user_id=user.id,
        details={"sessions_revoked": revoked})
    session.flush()
    return {"reset": True}
@router.patch("/users/{user_id}/status")
def change_user_status(
    user_id: uuid.UUID,
    body: UserStatusRequest,
    admin: User = Depends(get_staff_or_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, str]:
    admin_role_id = session.scalar(select(Role.id).where(Role.key == "admin"))
    demoting_admin = False
    if body.status != "active" and admin_role_id is not None:
        target_role_id = session.scalar(select(User.role_id).where(User.id == user_id))
        demoting_admin = target_role_id == admin_role_id
    if demoting_admin:
        # M11-6: never leave SOFRA without an active administrator. The admin
        # rows are locked in a deterministic order first so two concurrent
        # demotions cannot both observe "another admin exists" and commit.
        active_admins = list(
            session.scalars(
                select(User)
                .where(User.role_id == admin_role_id, User.status == "active")
                .order_by(User.id)
                .with_for_update()
            )
        )
        if [row.id for row in active_admins] == [user_id]:
            raise HTTPException(
                status_code=409,
                detail="The last active administrator cannot be deactivated.",
            )
    user = session.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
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


@router.get("/users", response_model=AdminUserPage)
def list_admin_users(
    admin: User = Depends(get_staff_or_admin_user),
    session: Session = Depends(get_db),
    search: str = Query(default="", max_length=100),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> AdminUserPage:
    del admin
    conditions = []
    if search.strip():
        term = f"%{search.strip()}%"
        conditions.append(
            or_(
                User.phone_e164.ilike(term),
                cast(User.id, String).ilike(term),
                User.username.ilike(term),
                User.full_name.ilike(term),
            )
        )
    total = (
        session.scalar(select(func.count()).select_from(User).where(*conditions)) or 0
    )
    users = session.scalars(
        select(User)
        .options(joinedload(User.global_role))
        .where(*conditions)
        .order_by(User.created_at.desc(), User.id)
        .offset(offset)
        .limit(limit)
    ).unique()
    return AdminUserPage(
        items=[_admin_user_item(user) for user in users],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/users/{user_id}", response_model=AdminUserDetail)
def get_admin_user_detail(
    user_id: uuid.UUID,
    admin: User = Depends(get_staff_or_admin_user),
    session: Session = Depends(get_db),
) -> AdminUserDetail:
    del admin
    user = session.scalar(
        select(User)
        .options(joinedload(User.global_role))
        .where(User.id == user_id)
    )
    if user is None:
        raise HTTPException(status_code=404, detail="User not found.")
    store_memberships = session.scalars(
        select(StoreMembership)
        .options(
            joinedload(StoreMembership.user),
            joinedload(StoreMembership.store),
            joinedload(StoreMembership.store_role),
        )
        .where(StoreMembership.user_id == user_id)
        .order_by(StoreMembership.created_at.desc(), StoreMembership.id)
    ).unique()
    brand_memberships = session.scalars(
        select(BrandMembership)
        .options(
            joinedload(BrandMembership.brand),
            selectinload(BrandMembership.branch_scopes),
        )
        .where(BrandMembership.user_id == user_id)
        .order_by(BrandMembership.created_at.desc(), BrandMembership.id)
    ).unique()
    memberships: list[AdminStoreMembershipItem | AdminBrandMembershipItem] = [
        AdminStoreMembershipItem(
            id=row.id,
            store_id=row.store_id,
            user_id=row.user_id,
            phone_e164=row.user.phone_e164,
            store_role_id=row.store_role_id,
            store_role_key=row.store_role.key,
            store_role_name=row.store_role.name,
            store_name=row.store.name,
            status=row.status,
            created_at=row.created_at,
        )
        for row in store_memberships
    ]
    memberships.extend(
        AdminBrandMembershipItem(
            id=row.id,
            brand_id=row.brand_id,
            brand_name=row.brand.name,
            user_id=row.user_id,
            role_key=row.role_key,
            status=row.status,
            created_at=row.created_at,
            branch_ids=[scope.branch_id for scope in row.branch_scopes],
        )
        for row in brand_memberships
    )
    return AdminUserDetail(
        **_admin_user_item(user).model_dump(), memberships=memberships
    )


@router.get(
    "/orders",
    response_model=AdminOrderPage,
)
def list_admin_orders(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    search: str = Query(default="", max_length=100),
    status: OrderStatus | None = Query(default=None),
    store_id: uuid.UUID | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
) -> AdminOrderPage:
    del admin
    conditions = _admin_order_conditions(search.strip(), status, store_id)
    total = (
        session.scalar(
            select(func.count())
            .select_from(Order)
            .join(User, User.id == Order.customer_id)
            .join(Branch, Branch.id == Order.branch_id)
            .join(Store, Store.id == Order.store_id)
            .where(*conditions)
        )
        or 0
    )
    rows = session.execute(
        _admin_order_page_query()
        .where(*conditions)
        .order_by(Order.created_at.desc(), Order.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return AdminOrderPage(
        items=[
            AdminOrderItem(
                id=row.id,
                store_id=row.store_id,
                branch_id=row.branch_id,
                customer_id=row.customer_id,
                status=row.status,
                total=row.total,
                currency=row.currency,
                created_at=row.created_at,
                customer_phone=row.customer_phone,
                branch_name=row.branch_name,
                store_name=row.store_name,
            )
            for row in rows
        ],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/orders/{order_id}",
    response_model=OrderResponse,
)
def get_admin_order(
    order_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> OrderResponse:
    # get_admin_user enforces global-admin RBAC and administrative MFA. The
    # explicit opt-out keeps ordinary store/customer callers on the test DB gate.
    return get_store_order(session, admin, order_id, enforce_test_database=False)


@router.patch(
    "/orders/{order_id}/status",
    response_model=OrderResponse,
)
def patch_admin_order_status(
    order_id: uuid.UUID,
    body: OrderStatusUpdateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> OrderResponse:
    # Delegate policy and event recording to the same transition service the
    # store route uses: illegal transitions keep their existing 409 response,
    # and the admin actor is recorded as such on the order event. The explicit
    # opt-out is reachable only after get_admin_user's RBAC/MFA checks.
    updated = update_order_status(
        session,
        admin,
        order_id,
        body.status,
        body.reason,
        enforce_test_database=False,
    )
    record_event(
        session,
        "admin.order.status_changed",
        actor_user_id=admin.id,
        details={
            "order_id": str(order_id),
            "status": body.status,
            "actor_type": "admin",
        },
    )
    session.flush()
    return updated


@router.get(
    "/stores/{store_id}/roles",
    response_model=list[StoreRoleAdminResponse],
)
def list_store_roles(
    store_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[StoreRoleAdminResponse]:
    del admin
    if session.get(Store, store_id) is None:
        raise HTTPException(status_code=404, detail="Store not found.")
    roles = session.scalars(
        select(StoreRole)
        .where(StoreRole.store_id == store_id, StoreRole.is_active.is_(True))
        .order_by(StoreRole.key)
    )
    result: list[StoreRoleAdminResponse] = []
    for role in roles:
        keys = list(
            session.scalars(
                select(Permission.key)
                .join(
                    StoreRolePermission,
                    StoreRolePermission.permission_id == Permission.id,
                )
                .where(
                    StoreRolePermission.store_role_id == role.id,
                    Permission.is_active.is_(True),
                )
                .order_by(Permission.key)
            )
        )
        item = StoreRoleAdminResponse.model_validate(role, from_attributes=True)
        item.permission_keys = keys
        result.append(item)
    return result


@router.get(
    "/stores/{store_id}/memberships",
    response_model=list[StoreMembershipAdminResponse],
)
def list_store_memberships(
    store_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[StoreMembershipAdminResponse]:
    del admin
    if session.get(Store, store_id) is None:
        raise HTTPException(status_code=404, detail="Store not found.")
    memberships = session.scalars(
        select(StoreMembership)
        .options(
            joinedload(StoreMembership.user),
            joinedload(StoreMembership.store_role),
        )
        .where(StoreMembership.store_id == store_id)
        .order_by(StoreMembership.created_at.desc())
    )
    return [
        StoreMembershipAdminResponse(
            id=membership.id,
            store_id=membership.store_id,
            user_id=membership.user_id,
            phone_e164=membership.user.phone_e164,
            store_role_id=membership.store_role_id,
            store_role_key=membership.store_role.key,
            store_role_name=membership.store_role.name,
            status=membership.status,
            created_at=membership.created_at,
        )
        for membership in memberships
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
    if user is None or user.status != "active" or user.phone_verified_at is None:
        raise HTTPException(status_code=404, detail="Eligible user not found.")
    if role is None:
        raise HTTPException(status_code=404, detail="Store role not found.")
    # M11-3: a duplicate membership would violate uq_store_memberships_store_user
    # and surface as an unhandled 500. Reject it explicitly and still catch the
    # unique violation for the concurrent-request race.
    if (
        session.scalar(
            select(StoreMembership.id).where(
                StoreMembership.store_id == store_id,
                StoreMembership.user_id == user.id,
            )
        )
        is not None
    ):
        raise HTTPException(
            status_code=409, detail="The user is already a member of this store."
        )
    membership = StoreMembership(
        store_id=store_id,
        user_id=user.id,
        store_role_id=role.id,
        status="active",
    )
    session.add(membership)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=409, detail="The user is already a member of this store."
        ) from None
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
        # ``status`` is the membership's own state: suspending or revoking a
        # membership never changes the user account (M11-9), and re-activating
        # a membership requires an active role, which was just validated.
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


@router.get("/audit-log", response_model=AdminAuditLogPage)
def list_admin_audit_log(
    event_type: str | None = Query(default=None, max_length=100),
    actor_user_id: uuid.UUID | None = Query(default=None),
    subject_user_id: uuid.UUID | None = Query(default=None),
    from_date: datetime | None = Query(default=None),
    to_date: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> AdminAuditLogPage:
    """Read append-only administrative events with bounded, filtered pagination."""
    del admin
    conditions = []
    if event_type:
        conditions.append(AuthAuditLog.event_type == event_type)
    if actor_user_id is not None:
        conditions.append(AuthAuditLog.actor_user_id == actor_user_id)
    if subject_user_id is not None:
        conditions.append(AuthAuditLog.subject_user_id == subject_user_id)
    if from_date is not None:
        conditions.append(AuthAuditLog.created_at >= _as_utc(from_date))
    if to_date is not None:
        conditions.append(AuthAuditLog.created_at < _as_utc(to_date))
    statement = select(AuthAuditLog).where(*conditions)
    total = int(
        session.scalar(select(func.count()).select_from(statement.subquery())) or 0
    )
    rows = session.scalars(
        statement.order_by(AuthAuditLog.created_at.desc(), AuthAuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    )
    items = [
        AdminAuditLogItem(
            id=row.id,
            event_type=row.event_type,
            actor_user_id=row.actor_user_id,
            subject_user_id=row.subject_user_id,
            created_at=row.created_at,
            details={
                key: _safe_audit_detail(key, value)
                for key, value in (row.details or {}).items()
                if key in _AUDIT_DETAIL_ALLOWLIST
            },
        )
        for row in rows
    ]
    return AdminAuditLogPage(items=items, total=total, offset=offset, limit=limit)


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
    if any(item.key in NON_ASSIGNABLE_STORE_PERMISSIONS for item in permissions):
        raise HTTPException(
            status_code=422,
            detail="One or more permissions cannot be assigned to store roles.",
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
