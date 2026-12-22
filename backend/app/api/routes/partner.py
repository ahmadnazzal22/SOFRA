"""Restaurant Partner API (store-scoped).

Every route resolves the store from the URL first, proves the caller has an
active membership in *that* store, and then enforces the approved permission
key. Branch ids are always resolved *within* the store from the URL, so a branch
belonging to another store is reported as not found rather than granting
cross-store access (IDOR-safe).

This namespace is deliberately separate from the SOFRA administration API
(``/admin``): partners never receive administration capabilities, and the
administration API never depends on partner membership.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.api.routes.catalog import _branch_is_public
from app.db.session import get_db
from app.models.catalog import (
    Branch,
    BranchItem,
    BranchOpeningHour,
    Brand,
    Category,
    Item,
    Menu,
)
from app.models.identity import User
from app.models.stores import Store, StoreMembership, StoreRole
from app.schemas.catalog import (
    BranchItemResponse,
    BranchItemUpdateRequest,
    BranchLocationUpdateRequest,
    BranchProfileUpdateRequest,
    BranchResponse,
    BranchSettingsUpdateRequest,
    BranchSummaryResponse,
    BrandResponse,
    CatalogCategoryResponse,
    CatalogItemResponse,
    CategoryCreateRequest,
    CategoryResponse,
    CategoryUpdateRequest,
    ItemCreateRequest,
    ItemResponse,
    ItemUpdateRequest,
    MenuCatalogResponse,
    MenuCreateRequest,
    MenuResponse,
    MenuUpdateRequest,
    OpeningHourCreateRequest,
    OpeningHourResponse,
    OpeningHourUpdateRequest,
    PermissionSetResponse,
    StaffMemberResponse,
    StoreBranchCreateRequest,
    StoreDetailResponse,
    StoreSummaryResponse,
)
from app.services.audit import record_event
from app.services.authorization import AuthorizationDenied, require_store_permission
from app.services.catalog_import.provenance import mark_manually_edited
from app.services.partner_access import (
    accessible_store_ids,
    active_membership,
    effective_permission_keys,
    is_admin,
    require_partner_store,
)

router = APIRouter(prefix="/partner", tags=["partner"])


# ---------------------------------------------------------------------------
# Authorization helpers
# ---------------------------------------------------------------------------


def _store_or_404(session: Session, user: User, store_id: uuid.UUID) -> Store:
    try:
        return require_partner_store(session, user, store_id)
    except AuthorizationDenied as exc:
        raise HTTPException(status_code=404, detail="Store not found.") from exc


def _require_store_permission(
    session: Session, user: User, store_id: uuid.UUID, permission_key: str
) -> None:
    try:
        require_store_permission(session, user, store_id, permission_key)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=403, detail="Insufficient permissions."
        ) from exc


def _branch_in_store(
    session: Session, store_id: uuid.UUID, branch_id: uuid.UUID
) -> Branch:
    branch = session.scalar(
        select(Branch).where(Branch.id == branch_id, Branch.store_id == store_id)
    )
    if branch is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    return branch


def _role_for(
    session: Session, user: User, store_id: uuid.UUID
) -> StoreRole | None:
    if is_admin(user):
        return None
    membership = active_membership(session, user.id, store_id)
    return membership.store_role if membership is not None else None


# ---------------------------------------------------------------------------
# Response builders
# ---------------------------------------------------------------------------


def _branch_coordinates(
    session: Session, branch_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[float | None, float | None]]:
    if not branch_ids:
        return {}
    rows = session.execute(
        select(
            Branch.id,
            func.ST_Y(Branch.location),
            func.ST_X(Branch.location),
        ).where(Branch.id.in_(branch_ids))
    ).all()
    return {row[0]: (row[1], row[2]) for row in rows}


def _branch_response(
    branch: Branch,
    coordinates: dict[uuid.UUID, tuple[float | None, float | None]],
    is_active: bool = True,
) -> BranchResponse:
    latitude, longitude = coordinates.get(branch.id, (None, None))
    return BranchResponse(
        id=branch.id,
        store_id=branch.store_id,
        brand_id=branch.brand_id,
        name=branch.name,
        address=branch.address,
        timezone_name=branch.timezone_name,
        latitude=latitude,
        longitude=longitude,
        review_status=branch.review_status,
        city=branch.city,
        district=branch.district,
        contact_label=branch.contact_label,
        is_test_data=branch.is_test_data,
        test_data_retired=branch.test_data_retired,
        data_verification_status=branch.data_verification_status,
        location_source=branch.location_source,
        test_service_status=branch.test_service_status,
        delivery_radius_m=branch.delivery_radius_m,
        delivery_fee=branch.delivery_fee,
        delivery_policy_source=branch.delivery_policy_source,
        source_key=branch.source_key,
        manually_edited_at=branch.manually_edited_at,
        created_at=branch.created_at,
        updated_at=branch.updated_at,
        # Main-branch BranchResponse gained these fields after the partner
        # surface was written; pass the persisted values through. is_active
        # is the catalog's computed public-visibility flag (no such column).
        is_active=is_active,
        delivery_enabled=branch.delivery_enabled,
        temporarily_closed_until=branch.temporarily_closed_until,
        temporary_closure_reason=branch.temporary_closure_reason,
    )


def _branch_responses(
    session: Session, branches: list[Branch]
) -> list[BranchResponse]:
    coordinates = _branch_coordinates(session, [branch.id for branch in branches])
    return [
        _branch_response(
            branch, coordinates, is_active=_branch_is_public(session, branch)
        )
        for branch in branches
    ]


def _store_summary(
    session: Session,
    user: User,
    store: Store,
    permissions: set[str],
) -> StoreSummaryResponse:
    role = _role_for(session, user, store.id)
    branch_count = (
        session.scalar(
            select(func.count(Branch.id)).where(Branch.store_id == store.id)
        )
        or 0
    )
    return StoreSummaryResponse(
        id=store.id,
        name=store.name,
        is_active=store.is_active,
        role_key=role.key if role is not None else None,
        role_name=role.name if role is not None else None,
        branch_count=branch_count,
        permissions=sorted(permissions),
    )


# ---------------------------------------------------------------------------
# Stores, brands, permissions, staff
# ---------------------------------------------------------------------------


@router.get("/stores", response_model=list[StoreSummaryResponse])
def list_partner_stores(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[StoreSummaryResponse]:
    store_ids = accessible_store_ids(session, user)
    if not store_ids:
        return []
    stores = session.scalars(
        select(Store).where(Store.id.in_(store_ids)).order_by(Store.name)
    )
    summaries: list[StoreSummaryResponse] = []
    for store in stores:
        permissions = effective_permission_keys(session, user, store.id)
        summaries.append(_store_summary(session, user, store, permissions))
    return summaries


@router.get("/stores/{store_id}", response_model=StoreDetailResponse)
def get_partner_store(
    store_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> StoreDetailResponse:
    store = _store_or_404(session, user, store_id)
    permissions = effective_permission_keys(session, user, store.id)
    summary = _store_summary(session, user, store, permissions)
    branches = list(
        session.scalars(
            select(Branch)
            .where(Branch.store_id == store.id)
            .order_by(Branch.name, Branch.id)
        )
    )
    return StoreDetailResponse(
        **summary.model_dump(),
        created_at=store.created_at,
        branches=[
            BranchSummaryResponse(
                id=branch.id,
                name=branch.name,
                city=branch.city,
                district=branch.district,
                review_status=branch.review_status,
                address=branch.address,
            )
            for branch in branches
        ],
    )


@router.get(
    "/stores/{store_id}/permissions", response_model=PermissionSetResponse
)
def get_partner_store_permissions(
    store_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> PermissionSetResponse:
    store = _store_or_404(session, user, store_id)
    role = _role_for(session, user, store.id)
    return PermissionSetResponse(
        store_id=store.id,
        role_key=role.key if role is not None else None,
        role_name=role.name if role is not None else None,
        permissions=sorted(effective_permission_keys(session, user, store.id)),
    )


@router.get("/brands", response_model=list[BrandResponse])
def list_partner_brands(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[BrandResponse]:
    """List brands that already have a branch in one of the caller's stores.

    Brands are SOFRA-managed and shared; partners select an existing brand when
    adding a branch. Brand creation stays with SOFRA administration.
    """
    store_ids = accessible_store_ids(session, user)
    if not store_ids:
        return []
    brands = session.scalars(
        select(Brand)
        .join(Branch, Branch.brand_id == Brand.id)
        .where(Branch.store_id.in_(store_ids))
        .distinct()
        .order_by(Brand.name)
    )
    return [BrandResponse.model_validate(row, from_attributes=True) for row in brands]


@router.get(
    "/stores/{store_id}/staff", response_model=list[StaffMemberResponse]
)
def list_partner_staff(
    store_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[StaffMemberResponse]:
    """Read-only staff directory.

    Partner-initiated invitations are intentionally not exposed: the invitation
    contract is SOFRA-administration only (``memberships.manage``). See the
    permissions documentation for the rationale.
    """
    store = _store_or_404(session, user, store_id)
    _require_store_permission(session, user, store.id, "staff.read")
    rows = session.execute(
        select(StoreMembership, StoreRole)
        .join(StoreRole, StoreRole.id == StoreMembership.store_role_id)
        .where(StoreMembership.store_id == store.id)
        .order_by(StoreRole.name, StoreMembership.created_at)
        .offset(offset)
        .limit(limit)
    ).all()
    return [
        StaffMemberResponse(
            membership_id=membership.id,
            user_id=membership.user_id,
            phone_e164=membership.user.phone_e164,
            status=membership.status,
            role_key=role.key,
            role_name=role.name,
            created_at=membership.created_at,
        )
        for membership, role in rows
    ]


# ---------------------------------------------------------------------------
# Branches
# ---------------------------------------------------------------------------


@router.get(
    "/stores/{store_id}/branches", response_model=list[BranchResponse]
)
def list_partner_branches(
    store_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[BranchResponse]:
    store = _store_or_404(session, user, store_id)
    _require_store_permission(session, user, store.id, "store.profile.read")
    branches = list(
        session.scalars(
            select(Branch)
            .where(Branch.store_id == store.id)
            .order_by(Branch.name, Branch.id)
        )
    )
    return _branch_responses(session, branches)


@router.post(
    "/stores/{store_id}/branches",
    response_model=BranchResponse,
    status_code=201,
)
def create_partner_branch(
    store_id: uuid.UUID,
    body: StoreBranchCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    store = _store_or_404(session, user, store_id)
    _require_store_permission(session, user, store.id, "store.settings.manage")
    brand = session.scalar(select(Brand).where(Brand.id == body.brand_id))
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    branch = Branch(
        brand_id=brand.id,
        store_id=store.id,
        name=body.name.strip(),
        address=body.address,
        timezone_name=body.timezone_name,
    )
    if body.latitude is not None and body.longitude is not None:
        branch.location = WKTElement(
            f"POINT({body.longitude} {body.latitude})", srid=4326
        )
    mark_manually_edited(branch)
    session.add(branch)
    session.flush()
    record_event(
        session,
        "partner.branch.created",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "brand_id": str(brand.id),
        },
    )
    return _branch_response(
        branch,
        _branch_coordinates(session, [branch.id]),
        is_active=_branch_is_public(session, branch),
    )


@router.get(
    "/stores/{store_id}/branches/{branch_id}", response_model=BranchResponse
)
def get_partner_branch(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "store.profile.read")
    coordinates = _branch_coordinates(session, [branch.id])
    is_public = _branch_is_public(session, branch)
    return _branch_response(branch, coordinates, is_active=is_public)


@router.patch(
    "/stores/{store_id}/branches/{branch_id}/profile",
    response_model=BranchResponse,
)
def update_partner_branch_profile(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: BranchProfileUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "store.profile.manage")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(branch, key, value.strip() if isinstance(value, str) else value)
    mark_manually_edited(branch)
    session.flush()
    record_event(
        session,
        "partner.branch.profile_updated",
        actor_user_id=user.id,
        details={"store_id": str(store.id), "branch_id": str(branch.id)},
    )
    coordinates = _branch_coordinates(session, [branch.id])
    is_public = _branch_is_public(session, branch)
    return _branch_response(branch, coordinates, is_active=is_public)


@router.put(
    "/stores/{store_id}/branches/{branch_id}/location",
    response_model=BranchResponse,
)
def update_partner_branch_location(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: BranchLocationUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "store.profile.manage")
    branch.location = WKTElement(f"POINT({body.longitude} {body.latitude})", srid=4326)
    mark_manually_edited(branch)
    session.flush()
    record_event(
        session,
        "partner.branch.location_updated",
        actor_user_id=user.id,
        details={"store_id": str(store.id), "branch_id": str(branch.id)},
    )
    coordinates = _branch_coordinates(session, [branch.id])
    is_public = _branch_is_public(session, branch)
    return _branch_response(branch, coordinates, is_active=is_public)


@router.patch(
    "/stores/{store_id}/branches/{branch_id}/settings",
    response_model=BranchResponse,
)
def update_partner_branch_settings(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: BranchSettingsUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "store.settings.manage")
    branch.timezone_name = body.timezone_name
    mark_manually_edited(branch)
    session.flush()
    record_event(
        session,
        "partner.branch.settings_updated",
        actor_user_id=user.id,
        details={"store_id": str(store.id), "branch_id": str(branch.id)},
    )
    coordinates = _branch_coordinates(session, [branch.id])
    is_public = _branch_is_public(session, branch)
    return _branch_response(branch, coordinates, is_active=is_public)


# ---------------------------------------------------------------------------
# Opening hours
# ---------------------------------------------------------------------------


@router.get(
    "/stores/{store_id}/branches/{branch_id}/opening-hours",
    response_model=list[OpeningHourResponse],
)
def list_partner_opening_hours(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[OpeningHourResponse]:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "store.profile.read")
    hours = session.scalars(
        select(BranchOpeningHour)
        .where(BranchOpeningHour.branch_id == branch.id)
        .order_by(BranchOpeningHour.day_of_week, BranchOpeningHour.opens_at)
    )
    return [
        OpeningHourResponse.model_validate(row, from_attributes=True) for row in hours
    ]


@router.post(
    "/stores/{store_id}/branches/{branch_id}/opening-hours",
    response_model=OpeningHourResponse,
    status_code=201,
)
def create_partner_opening_hour(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: OpeningHourCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OpeningHourResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "store.settings.manage")
    hour = BranchOpeningHour(branch_id=branch.id, **body.model_dump())
    session.add(hour)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="This opening-hours interval already exists."
        ) from exc
    record_event(
        session,
        "partner.opening_hours.created",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "hour_id": str(hour.id),
        },
    )
    return OpeningHourResponse.model_validate(hour, from_attributes=True)


@router.patch(
    "/stores/{store_id}/branches/{branch_id}/opening-hours/{hour_id}",
    response_model=OpeningHourResponse,
)
def update_partner_opening_hour(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    hour_id: uuid.UUID,
    body: OpeningHourUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OpeningHourResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "store.settings.manage")
    hour = session.scalar(
        select(BranchOpeningHour)
        .where(
            BranchOpeningHour.id == hour_id,
            BranchOpeningHour.branch_id == branch.id,
        )
        .with_for_update()
    )
    if hour is None:
        raise HTTPException(status_code=404, detail="Opening-hours interval not found.")
    updates = body.model_dump(exclude_unset=True)
    opens_at = updates.get("opens_at", hour.opens_at)
    closes_at = updates.get("closes_at", hour.closes_at)
    if opens_at == closes_at:
        raise HTTPException(
            status_code=422, detail="Opening and closing times must differ."
        )
    for key, value in updates.items():
        setattr(hour, key, value)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="This opening-hours interval already exists."
        ) from exc
    record_event(
        session,
        "partner.opening_hours.updated",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "hour_id": str(hour.id),
        },
    )
    return OpeningHourResponse.model_validate(hour, from_attributes=True)


# ---------------------------------------------------------------------------
# Menus, categories, items
# ---------------------------------------------------------------------------


@router.get(
    "/stores/{store_id}/branches/{branch_id}/menus",
    response_model=list[MenuResponse],
)
def list_partner_menus(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[MenuResponse]:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "menu.read")
    menus = session.scalars(
        select(Menu)
        .where(Menu.branch_id == branch.id)
        .order_by(Menu.sort_order, Menu.name)
    )
    return [MenuResponse.model_validate(row, from_attributes=True) for row in menus]


@router.post(
    "/stores/{store_id}/branches/{branch_id}/menus",
    response_model=MenuResponse,
    status_code=201,
)
def create_partner_menu(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    body: MenuCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MenuResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "menu.manage")
    menu = Menu(branch_id=branch.id, **body.model_dump())
    mark_manually_edited(menu)
    session.add(menu)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="A menu with this name already exists."
        ) from exc
    record_event(
        session,
        "partner.menu.created",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "menu_id": str(menu.id),
        },
    )
    return MenuResponse.model_validate(menu, from_attributes=True)


@router.patch(
    "/stores/{store_id}/branches/{branch_id}/menus/{menu_id}",
    response_model=MenuResponse,
)
def update_partner_menu(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    menu_id: uuid.UUID,
    body: MenuUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MenuResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "menu.manage")
    menu = session.scalar(
        select(Menu)
        .where(Menu.id == menu_id, Menu.branch_id == branch.id)
        .with_for_update()
    )
    if menu is None:
        raise HTTPException(status_code=404, detail="Menu not found.")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(menu, key, value)
    mark_manually_edited(menu)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="A menu with this name already exists."
        ) from exc
    record_event(
        session,
        "partner.menu.updated",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "menu_id": str(menu.id),
        },
    )
    return MenuResponse.model_validate(menu, from_attributes=True)


@router.get(
    "/stores/{store_id}/branches/{branch_id}/menus/{menu_id}/catalog",
    response_model=MenuCatalogResponse,
)
def get_partner_menu_catalog(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    menu_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MenuCatalogResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "menu.read")
    menu = session.scalar(
        select(Menu)
        .options(
            selectinload(Menu.categories)
            .selectinload(Category.items)
            .selectinload(Item.branch_prices)
        )
        .where(Menu.id == menu_id, Menu.branch_id == branch.id)
    )
    if menu is None:
        raise HTTPException(status_code=404, detail="Menu not found.")
    categories: list[CatalogCategoryResponse] = []
    for category in sorted(menu.categories, key=lambda row: (row.sort_order, row.name)):
        items: list[CatalogItemResponse] = []
        for item in sorted(category.items, key=lambda row: (row.sort_order, row.name)):
            branch_item = next(
                (row for row in item.branch_prices if row.branch_id == branch.id), None
            )
            items.append(
                CatalogItemResponse(
                    **ItemResponse.model_validate(
                        item, from_attributes=True
                    ).model_dump(),
                    branch_item=(
                        BranchItemResponse.model_validate(
                            branch_item, from_attributes=True
                        )
                        if branch_item is not None
                        else None
                    ),
                )
            )
        categories.append(
            CatalogCategoryResponse(
                **CategoryResponse.model_validate(
                    category, from_attributes=True
                ).model_dump(),
                items=items,
            )
        )
    return MenuCatalogResponse(
        **MenuResponse.model_validate(menu, from_attributes=True).model_dump(),
        categories=categories,
    )


@router.post(
    "/stores/{store_id}/branches/{branch_id}/menus/{menu_id}/categories",
    response_model=CategoryResponse,
    status_code=201,
)
def create_partner_category(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    menu_id: uuid.UUID,
    body: CategoryCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CategoryResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "menu.manage")
    menu = session.scalar(
        select(Menu).where(Menu.id == menu_id, Menu.branch_id == branch.id)
    )
    if menu is None:
        raise HTTPException(status_code=404, detail="Menu not found.")
    category = Category(menu_id=menu.id, **body.model_dump())
    mark_manually_edited(category)
    session.add(category)
    session.flush()
    record_event(
        session,
        "partner.category.created",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "menu_id": str(menu.id),
            "category_id": str(category.id),
        },
    )
    return CategoryResponse.model_validate(category, from_attributes=True)


@router.patch(
    "/stores/{store_id}/branches/{branch_id}/categories/{category_id}",
    response_model=CategoryResponse,
)
def update_partner_category(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    category_id: uuid.UUID,
    body: CategoryUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CategoryResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "menu.manage")
    category = session.scalar(
        select(Category)
        .join(Menu, Menu.id == Category.menu_id)
        .where(Category.id == category_id, Menu.branch_id == branch.id)
        .with_for_update()
    )
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found.")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(category, key, value)
    mark_manually_edited(category)
    session.flush()
    record_event(
        session,
        "partner.category.updated",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "category_id": str(category.id),
        },
    )
    return CategoryResponse.model_validate(category, from_attributes=True)


@router.post(
    "/stores/{store_id}/branches/{branch_id}/categories/{category_id}/items",
    response_model=ItemResponse,
    status_code=201,
)
def create_partner_item(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    category_id: uuid.UUID,
    body: ItemCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ItemResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "menu.manage")
    category = session.scalar(
        select(Category)
        .join(Menu, Menu.id == Category.menu_id)
        .where(Category.id == category_id, Menu.branch_id == branch.id)
    )
    if category is None:
        raise HTTPException(status_code=404, detail="Category not found.")
    item = Item(
        category_id=category.id,
        image_url=str(body.image_url) if body.image_url else None,
        **body.model_dump(exclude={"image_url"}),
    )
    mark_manually_edited(item)
    session.add(item)
    session.flush()
    record_event(
        session,
        "partner.item.created",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "item_id": str(item.id),
        },
    )
    return ItemResponse.model_validate(item, from_attributes=True)


@router.patch(
    "/stores/{store_id}/branches/{branch_id}/items/{item_id}",
    response_model=ItemResponse,
)
def update_partner_item(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ItemUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ItemResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "menu.manage")
    item = session.scalar(
        select(Item)
        .join(Category, Category.id == Item.category_id)
        .join(Menu, Menu.id == Category.menu_id)
        .where(Item.id == item_id, Menu.branch_id == branch.id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found.")
    updates = body.model_dump(exclude_unset=True)
    if "image_url" in updates:
        updates["image_url"] = (
            str(updates["image_url"]) if updates["image_url"] else None
        )
    for key, value in updates.items():
        setattr(item, key, value)
    mark_manually_edited(item)
    session.flush()
    record_event(
        session,
        "partner.item.updated",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "item_id": str(item.id),
        },
    )
    return ItemResponse.model_validate(item, from_attributes=True)


@router.put(
    "/stores/{store_id}/branches/{branch_id}/items/{item_id}/price",
    response_model=BranchItemResponse,
)
def set_partner_item_price(
    store_id: uuid.UUID,
    branch_id: uuid.UUID,
    item_id: uuid.UUID,
    body: BranchItemUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchItemResponse:
    store = _store_or_404(session, user, store_id)
    branch = _branch_in_store(session, store.id, branch_id)
    _require_store_permission(session, user, store.id, "menu.manage")
    item_belongs_to_branch = session.scalar(
        select(Item.id)
        .join(Category, Category.id == Item.category_id)
        .join(Menu, Menu.id == Category.menu_id)
        .where(Item.id == item_id, Menu.branch_id == branch.id)
    )
    if item_belongs_to_branch is None:
        raise HTTPException(status_code=404, detail="Item not found.")
    branch_item = session.scalar(
        select(BranchItem)
        .where(BranchItem.branch_id == branch.id, BranchItem.item_id == item_id)
        .with_for_update()
    )
    if branch_item is None:
        branch_item = BranchItem(
            branch_id=branch.id, item_id=item_id, **body.model_dump()
        )
        session.add(branch_item)
    else:
        for key, value in body.model_dump().items():
            setattr(branch_item, key, value)
    mark_manually_edited(branch_item)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="The branch price could not be saved."
        ) from exc
    record_event(
        session,
        "partner.item.price_updated",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "item_id": str(item_id),
        },
    )
    return BranchItemResponse.model_validate(branch_item, from_attributes=True)
