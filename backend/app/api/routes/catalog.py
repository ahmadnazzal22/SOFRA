from __future__ import annotations

import os
import re
import uuid
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from geoalchemy2 import Geography
from geoalchemy2.elements import WKTElement
from pydantic import BaseModel, Field
from sqlalchemy import Boolean, Float, and_, case, cast, delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.deps import get_admin_user, get_current_user
from app.db.session import get_db
from app.models.catalog import (
    Branch,
    BranchItem,
    BranchOpeningHour,
    BranchOpeningHourException,
    Brand,
    BrandMembership,
    BrandMembershipBranch,
    Category,
    Item,
    Menu,
)
from app.models.catalog_sources import (
    SourceCatalogItem,
    SourceImportBatch,
    SourceMenu,
    SourceRestaurant,
)
from app.models.identity import User
from app.models.stores import Store, StoreMembership
from app.schemas.catalog import (
    BranchBrandUpdateRequest,
    BranchClosureUpdateRequest,
    BranchCreateRequest,
    BranchItemResponse,
    BranchItemUpdateRequest,
    BranchLocationUpdateRequest,
    BranchProfileUpdateRequest,
    BranchResponse,
    BranchReviewRequest,
    BranchSettingsUpdateRequest,
    BranchStatusResponse,
    BrandCreateRequest,
    BrandMembershipCreateRequest,
    BrandMembershipResponse,
    BrandMembershipUpdateRequest,
    BrandResponse,
    BrandReviewRequest,
    BrandUpdateRequest,
    CatalogCategoryResponse,
    CatalogItemResponse,
    CatalogSearchResponse,
    CatalogSearchResult,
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
    OpeningHourExceptionCreateRequest,
    OpeningHourExceptionResponse,
    OpeningHourExceptionUpdateRequest,
    OpeningHourResponse,
    OpeningHourUpdateRequest,
    PublicBrandResponse,
    PublicCategoryResponse,
    PublicItemResponse,
    PublicMenuResponse,
    StoreBranchCreateRequest,
    validate_exception_interval,
)
from app.schemas.catalog_source import (
    SourceCatalogItemResponse,
    SourceImportBatchResponse,
    SourceMenuReviewResponse,
    SourceRestaurantReviewResponse,
)
from app.services import arabic_search
from app.services.arabic_search import SEARCH_TRANSLATE_FROM, SEARCH_TRANSLATE_TO
from app.services.audit import record_event
from app.services.authorization import (
    AuthorizationDenied,
    require_branch_permission,
    require_brand_permission,
    require_store_permission,
)
from app.services.branch_hours import (
    branch_accepts_orders,
    evaluate_branch_open_state,
    evaluate_branch_open_states,
)
from app.services.catalog_source_import import parse_catalog_source
from app.services.store_provisioning import ProvisioningError, provision_store_roles

router = APIRouter(tags=["catalog"])
admin_router = APIRouter(prefix="/admin", tags=["catalog administration"])


def _brand_scope(
    session: Session, user: User
) -> tuple[list[uuid.UUID] | None, list[uuid.UUID]]:
    """Brand visibility for the admin/partner console bootstrap.

    Admins see every brand (``None``). Store staff see only the brands of
    stores where they hold an active membership, scoped to those stores.
    Anyone else (customers, couriers, staff without memberships) is denied.
    Returns ``(brand_ids_or_None, store_ids_for_scoping)``.
    """
    if user.global_role is not None and user.global_role.key == "admin":
        return None, []
    store_ids = list(
        session.scalars(
            select(StoreMembership.store_id).where(
                StoreMembership.user_id == user.id,
                StoreMembership.status == "active",
            )
        ).all()
    )
    if not store_ids:
        raise HTTPException(status_code=403, detail="Insufficient permissions.")
    brand_ids = list(
        session.scalars(
            select(Branch.brand_id)
            .where(Branch.store_id.in_(store_ids))
            .distinct()
        ).all()
    )
    return brand_ids, store_ids


class CatalogSourceDryRunRequest(BaseModel):
    source_path: str = Field(min_length=1, max_length=512)
    content: str = Field(min_length=1)


_ARABIC_SEARCH_FROM = SEARCH_TRANSLATE_FROM
_ARABIC_SEARCH_TO = SEARCH_TRANSLATE_TO
_ARABIC_SEARCH_TRANSLATION = str.maketrans(
    _ARABIC_SEARCH_FROM, _ARABIC_SEARCH_TO
)


def _normalize_exact_text(value: str) -> str:
    """Normalize text the same way the SQL exact-match expression does."""
    normalized = value.translate(
        str.maketrans(
            _ARABIC_SEARCH_FROM,
            _ARABIC_SEARCH_TO,
        )
    )
    normalized = re.sub(arabic_search.TASHKEEL_SQL_PATTERN, "", normalized)
    return normalized


def _search_terms(query: str) -> list[str]:
    # Strip Arabic diacritics first so diacritized queries are not split mid-word.
    normalized_query = re.sub(r"[\u064b-\u065f\u0670]", "", query.casefold())
    terms = re.findall(r"\w+", normalized_query, flags=re.UNICODE)
    return terms[:8] or [query.strip()]


def _parse_price_constraint(query: str) -> tuple | None:
    """Parse a price bound from the query.

    Supports ``أقل من N`` (price < N), ``أكثر من N`` (price > N) and
    ``بين A و B`` (A < price < B).
    """

    match = re.search(r"أقل من\s+(\d+(?:\.\d+)?)", query)
    if match:
        return ("<", Decimal(match.group(1)))
    match = re.search(r"أكثر من\s+(\d+(?:\.\d+)?)", query)
    if match:
        return (">", Decimal(match.group(1)))
    match = re.search(
        r"بين\s+(\d+(?:\.\d+)?)\s*(?:و|إلى|-)\s*(\d+(?:\.\d+)?)", query
    )
    if match:
        low, high = Decimal(match.group(1)), Decimal(match.group(2))
        if low > high:
            low, high = high, low
        return ("between", low, high)
    return None


def _expanded_search_terms(query: str) -> list[str]:
    """Return query terms plus Jordanian spelling variants for each token.

    ``شورما`` must find ``شاورما``, ``همبرغر`` must find ``برغر``/``برجر`` and
    ``مارغريتا`` must find ``مارجريتا`` (the spelling used in the source data).
    Literal matching alone was why the assistant reported items as missing while
    they were present in the catalog.
    """

    expanded: list[str] = []
    for term in arabic_search.search_terms(query):
        normalized = re.sub(
            r"[\u064b-\u065f\u0670]",
            "",
            term.translate(
                str.maketrans(
                    arabic_search.SEARCH_TRANSLATE_FROM,
                    arabic_search.SEARCH_TRANSLATE_TO,
                )
            ),
        )
        if normalized and normalized not in expanded:
            expanded.append(normalized)
        for variant in arabic_search.expand_terms(term):
            if variant and variant not in expanded:
                expanded.append(variant)
    if not expanded and query.strip():
        # Every token was dropped as filler (e.g. "وجبة" is a stopword, so
        # search_terms returns []). Fall back to the normalized tokens
        # first: rerank comparisons run against normalized text, so a raw
        # "ة" token would never match the normalized "ه" spelling. Keep
        # the raw query last for SQL matching against stored spellings.
        for token in arabic_search.normalize_arabic(query).split():
            if token not in expanded:
                expanded.append(token)
        raw = query.strip()
        if raw not in expanded:
            expanded.append(raw)
    return expanded[:32]


def _contains_pattern(value: str) -> str:
    escaped = value.strip()
    for character in ("\\", "%", "_"):
        escaped = escaped.replace(character, f"\\{character}")
    return f"%{escaped}%"


def _test_catalog_enabled(session: Session) -> bool:
    if (
        os.getenv("SOFRA_ENVIRONMENT") != "test"
        or os.getenv("SOFRA_ENABLE_TEST_CATALOG") != "1"
    ):
        return False
    db_name = session.scalar(text("SELECT current_database()"))
    return isinstance(db_name, str) and (db_name == "sofra_test" or bool(re.match(r"^sofra_test_[a-z0-9_]+$", db_name)))


def _branch_coordinates(
    session: Session, branch_ids: list[uuid.UUID]
) -> dict[uuid.UUID, tuple[float | None, float | None]]:
    """Fetch every branch point in one query (avoids per-row coordinate queries)."""
    if not branch_ids:
        return {}
    rows = session.execute(
        select(
            Branch.id,
            func.ST_Y(Branch.location),
            func.ST_X(Branch.location),
        ).where(Branch.id.in_(branch_ids))
    ).all()
    return {branch_id: (latitude, longitude) for branch_id, latitude, longitude in rows}


def _branch_response(
    session: Session,
    branch: Branch,
    *,
    allow_test_data: bool | None = None,
    coordinates: tuple[float | None, float | None] | None = None,
) -> BranchResponse:
    if coordinates is None:
        latitude, longitude = session.execute(
            select(func.ST_Y(Branch.location), func.ST_X(Branch.location)).where(
                Branch.id == branch.id
            )
        ).one()
    else:
        latitude, longitude = coordinates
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
        is_active=_branch_is_public(session, branch, allow_test_data=allow_test_data),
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
        delivery_enabled=branch.delivery_enabled,
        temporarily_closed_until=branch.temporarily_closed_until,
        temporary_closure_reason=branch.temporary_closure_reason,
    )


def _branch_status(session: Session, branch: Branch) -> BranchStatusResponse:
    state = evaluate_branch_open_state(session, branch)
    return BranchStatusResponse(
        branch_id=branch.id,
        is_open=state.is_open,
        is_temporarily_closed=state.is_temporarily_closed,
        accepts_orders=branch_accepts_orders(branch, state),
        source=state.source,
        timezone_name=branch.timezone_name,
        checked_at=state.local_time,
        reason=state.reason,
        temporarily_closed_until=state.temporarily_closed_until,
    )


def _get_branch(session: Session, branch_id: uuid.UUID) -> Branch:
    branch = session.scalar(
        select(Branch)
        .options(joinedload(Branch.store), joinedload(Branch.brand))
        .where(Branch.id == branch_id)
    )
    if branch is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    return branch


def _require_branch_permission(
    session: Session, user: User, branch_id: uuid.UUID, permission_key: str
) -> Branch:
    branch = _get_branch(session, branch_id)
    try:
        # Store membership or an explicit brand-scoped membership; evaluated per
        # branch so a brand grant can never spill into another brand's branch.
        require_branch_permission(session, user, branch.id, permission_key)
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=403, detail="Insufficient permissions."
        ) from exc
    return branch


def _branch_is_public(
    session: Session,
    branch: Branch,
    *,
    allow_test_data: bool | None = None,
) -> bool:
    is_test_data = bool(
        getattr(branch, "is_test_data", False)
        or getattr(branch.brand, "is_test_data", False)
    )
    if is_test_data:
        if not (
            branch.is_test_data
            and branch.brand.is_test_data
            and not branch.test_data_retired
            and branch.store.is_active
        ):
            return False
        if allow_test_data is None:
            allow_test_data = _test_catalog_enabled(session)
        return allow_test_data

    return bool(
        branch.review_status == "approved"
        and branch.brand.review_status == "approved"
        and branch.brand.is_active
        and branch.store.is_active
    )


def _public_catalog_conditions(allow_test_data: bool) -> list[object]:
    approved = and_(
        Branch.review_status == "approved",
        Brand.review_status == "approved",
        Brand.is_active.is_(True),
        Branch.is_test_data.is_(False),
        Brand.is_test_data.is_(False),
    )
    if allow_test_data:
        approved = or_(
            approved,
            and_(
                Branch.is_test_data.is_(True),
                Branch.test_data_retired.is_(False),
                Brand.is_test_data.is_(True),
            ),
        )
    return [approved, Store.is_active.is_(True)]


@admin_router.get("/source-imports", response_model=list[SourceImportBatchResponse])
def list_source_import_batches(
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[SourceImportBatchResponse]:
    del admin
    batches = session.scalars(
        select(SourceImportBatch).order_by(SourceImportBatch.created_at.desc())
    )
    return [
        SourceImportBatchResponse.model_validate(row, from_attributes=True)
        for row in batches
    ]


@admin_router.post("/source-imports/dry-run")
def dry_run_catalog_source(
    body: CatalogSourceDryRunRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> dict[str, object]:
    del admin, session
    source = parse_catalog_source(body.source_path, body.content)
    price_counts: dict[str, int] = {}
    review_counts: dict[str, int] = {}
    flag_counts: dict[str, int] = {}
    for item in source.items:
        price_counts[item.price_parse_status] = (
            price_counts.get(item.price_parse_status, 0) + 1
        )
        review_counts[item.review_status] = review_counts.get(item.review_status, 0) + 1
        for flag in item.review_flags:
            flag_counts[flag] = flag_counts.get(flag, 0) + 1
    return {
        "mode": "dry_run",
        "database_write": False,
        "source_path": source.source_path,
        "source_id": source.source_id,
        "source_sha256": source.source_sha256,
        "restaurants": len(source.restaurants),
        "menus": len(source.menus),
        "items": len(source.items),
        "unparsed_nonempty_lines": len(source.unparsed_nonempty_lines),
        "items_by_price_status": price_counts,
        "items_by_review_status": review_counts,
        "review_flags": flag_counts,
    }


@admin_router.get(
    "/source-imports/{batch_id}/restaurants",
    response_model=list[SourceRestaurantReviewResponse],
)
def list_source_import_restaurants(
    batch_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[SourceRestaurantReviewResponse]:
    del admin
    if (
        session.scalar(
            select(SourceImportBatch.id).where(SourceImportBatch.id == batch_id)
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Source import not found.")
    rows = session.execute(
        select(
            SourceRestaurant,
            func.count(SourceCatalogItem.id).label("item_count"),
            func.sum(
                case(
                    (SourceCatalogItem.price_parse_status != "parsed", 1),
                    else_=0,
                )
            ).label("items_missing_price_count"),
        )
        .outerjoin(
            SourceCatalogItem,
            and_(
                SourceCatalogItem.batch_id == SourceRestaurant.batch_id,
                SourceCatalogItem.restaurant_id == SourceRestaurant.id,
            ),
        )
        .where(SourceRestaurant.batch_id == batch_id)
        .group_by(SourceRestaurant.id)
        .order_by(SourceRestaurant.source_line)
        .offset(offset)
        .limit(limit)
    )
    return [
        SourceRestaurantReviewResponse(
            id=restaurant.id,
            batch_id=restaurant.batch_id,
            source_line=restaurant.source_line,
            source_name=restaurant.source_name,
            review_flags=restaurant.review_flags,
            review_status=restaurant.review_status,
            hours_proposal_type=restaurant.hours_proposal_type,
            hours_proposal_status=restaurant.hours_proposal_status,
            hours_proposal_source=restaurant.hours_proposal_source,
            hours_proposal=restaurant.hours_proposal,
            item_count=item_count,
            items_missing_price_count=items_missing_price_count or 0,
        )
        for restaurant, item_count, items_missing_price_count in rows
    ]


@admin_router.get(
    "/source-imports/{batch_id}/menus",
    response_model=list[SourceMenuReviewResponse],
)
def list_source_import_menus(
    batch_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    restaurant_id: uuid.UUID | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[SourceMenuReviewResponse]:
    del admin
    if (
        session.scalar(
            select(SourceImportBatch.id).where(SourceImportBatch.id == batch_id)
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Source import not found.")
    statement = select(SourceMenu).where(SourceMenu.batch_id == batch_id)
    if restaurant_id is not None:
        if (
            session.scalar(
                select(SourceRestaurant.id).where(
                    SourceRestaurant.id == restaurant_id,
                    SourceRestaurant.batch_id == batch_id,
                )
            )
            is None
        ):
            raise HTTPException(
                status_code=404, detail="Source restaurant not found in this import."
            )
        statement = statement.where(SourceMenu.restaurant_id == restaurant_id)
    records = session.scalars(
        statement.order_by(SourceMenu.source_line).offset(offset).limit(limit)
    )
    return [
        SourceMenuReviewResponse.model_validate(row, from_attributes=True)
        for row in records
    ]


@admin_router.get(
    "/source-imports/{batch_id}/items",
    response_model=list[SourceCatalogItemResponse],
)
def list_source_import_items(
    batch_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    restaurant_id: uuid.UUID | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[SourceCatalogItemResponse]:
    del admin
    if (
        session.scalar(
            select(SourceImportBatch.id).where(SourceImportBatch.id == batch_id)
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Source import not found.")
    statement = select(SourceCatalogItem).where(SourceCatalogItem.batch_id == batch_id)
    if restaurant_id is not None:
        if (
            session.scalar(
                select(SourceRestaurant.id).where(
                    SourceRestaurant.id == restaurant_id,
                    SourceRestaurant.batch_id == batch_id,
                )
            )
            is None
        ):
            raise HTTPException(
                status_code=404, detail="Source restaurant not found in this import."
            )
        statement = statement.where(SourceCatalogItem.restaurant_id == restaurant_id)
    records = session.scalars(
        statement.order_by(SourceCatalogItem.source_line).offset(offset).limit(limit)
    )
    return [
        SourceCatalogItemResponse.model_validate(row, from_attributes=True)
        for row in records
    ]


@admin_router.post("/brands", response_model=BrandResponse, status_code=201)
def create_brand(
    body: BrandCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> BrandResponse:
    brand = Brand(
        name=body.name.strip(),
        description=body.description,
        logo_url=str(body.logo_url) if body.logo_url else None,
    )
    session.add(brand)
    session.flush()
    record_event(
        session,
        "admin.catalog.brand_created",
        actor_user_id=admin.id,
        details={"brand_id": str(brand.id)},
    )
    return BrandResponse.model_validate(brand, from_attributes=True)


@admin_router.get("/brands", response_model=list[BrandResponse])
def list_brands(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[BrandResponse]:
    brand_ids, _store_ids = _brand_scope(session, user)
    query = select(Brand).order_by(Brand.created_at.desc())
    if brand_ids is not None:
        query = query.where(Brand.id.in_(brand_ids))
    brands = session.scalars(query.offset(offset).limit(limit))
    return [BrandResponse.model_validate(row, from_attributes=True) for row in brands]


@admin_router.patch("/brands/{brand_id}", response_model=BrandResponse)
def update_brand(
    brand_id: uuid.UUID,
    body: BrandUpdateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> BrandResponse:
    brand = session.scalar(select(Brand).where(Brand.id == brand_id).with_for_update())
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    updates = body.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] is not None:
        updates["name"] = updates["name"].strip()
    if "logo_url" in updates:
        updates["logo_url"] = str(updates["logo_url"]) if updates["logo_url"] else None
    for key, value in updates.items():
        setattr(brand, key, value)
    record_event(
        session,
        "admin.catalog.brand_updated",
        actor_user_id=admin.id,
        details={"brand_id": str(brand.id), "fields": sorted(updates)},
    )
    session.flush()
    return BrandResponse.model_validate(brand, from_attributes=True)


@admin_router.patch("/brands/{brand_id}/review", response_model=BrandResponse)
def review_brand(
    brand_id: uuid.UUID,
    body: BrandReviewRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> BrandResponse:
    brand = session.scalar(select(Brand).where(Brand.id == brand_id).with_for_update())
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    brand.review_status = body.review_status
    brand.is_active = body.review_status == "approved"
    record_event(
        session,
        "admin.catalog.brand_reviewed",
        actor_user_id=admin.id,
        details={"brand_id": str(brand.id), "review_status": brand.review_status},
    )
    session.flush()
    return BrandResponse.model_validate(brand, from_attributes=True)


@admin_router.post(
    "/brands/{brand_id}/branches", response_model=BranchResponse, status_code=201
)
def create_branch(
    brand_id: uuid.UUID,
    body: BranchCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    brand = session.scalar(select(Brand).where(Brand.id == brand_id))
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    store = Store(name=body.name.strip(), is_active=True)
    session.add(store)
    session.flush()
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
    session.add(branch)
    session.flush()
    try:
        provision_store_roles(session, store.id)
    except ProvisioningError as exc:
        raise HTTPException(
            status_code=503,
            detail="Store permission catalogue is not ready for provisioning.",
        ) from exc
    record_event(
        session,
        "admin.catalog.branch_created",
        actor_user_id=admin.id,
        details={"brand_id": str(brand.id), "branch_id": str(branch.id)},
    )
    return _branch_response(session, branch)


@admin_router.get("/brands/{brand_id}/branches", response_model=list[BranchResponse])
def list_brand_branches(
    brand_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[BranchResponse]:
    brand_ids, store_ids = _brand_scope(session, user)
    if session.scalar(select(Brand.id).where(Brand.id == brand_id)) is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    if brand_ids is not None and brand_id not in brand_ids:
        raise HTTPException(status_code=404, detail="Brand not found.")
    branch_query = (
        select(Branch)
        .options(joinedload(Branch.store))
        .where(Branch.brand_id == brand_id)
        .order_by(Branch.name, Branch.id)
    )
    if brand_ids is not None:
        branch_query = branch_query.where(Branch.store_id.in_(store_ids))
    branches = list(session.scalars(branch_query))
    coordinates = _branch_coordinates(session, [row.id for row in branches])
    return [
        _branch_response(session, row, coordinates=coordinates.get(row.id))
        for row in branches
    ]


@admin_router.patch("/branches/{branch_id}/review", response_model=BranchResponse)
def review_branch(
    branch_id: uuid.UUID,
    body: BranchReviewRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    branch = _get_branch(session, branch_id)
    if body.review_status == "approved":
        brand = session.get(Brand, branch.brand_id)
        if (
            brand is None
            or brand.review_status != "approved"
            or brand.is_active is not True
        ):
            raise HTTPException(
                status_code=409,
                detail="The parent brand must be approved and active.",
            )
        if branch.location is None:
            raise HTTPException(
                status_code=409,
                detail="A branch location is required before approval.",
            )
        has_hours = session.scalar(
            select(BranchOpeningHour.id).where(
                BranchOpeningHour.branch_id == branch.id,
                BranchOpeningHour.is_active.is_(True),
                BranchOpeningHour.verification_status == "confirmed",
            )
        )
        if has_hours is None:
            raise HTTPException(
                status_code=409,
                detail="At least one active opening-hours interval is required.",
            )
    branch.review_status = body.review_status
    record_event(
        session,
        "admin.catalog.branch_reviewed",
        actor_user_id=admin.id,
        details={
            "brand_id": str(branch.brand_id),
            "branch_id": str(branch.id),
            "review_status": branch.review_status,
        },
    )
    session.flush()
    return _branch_response(session, branch)


@admin_router.patch("/branches/{branch_id}/brand", response_model=BranchResponse)
def transfer_branch_brand(
    branch_id: uuid.UUID,
    body: BranchBrandUpdateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    """Move a branch to another brand (SOFRA administration only).

    Brand-scoped memberships are tied to the branch *and* brand by a composite
    foreign key, so the old brand's scopes for this branch are removed in the
    same transaction before the branch moves. The old brand's members therefore
    lose access immediately, and the new brand's members gain it.
    """
    branch = _get_branch(session, branch_id)
    if branch.brand_id == body.brand_id:
        return _branch_response(session, branch)
    new_brand = session.scalar(
        select(Brand).where(Brand.id == body.brand_id).with_for_update()
    )
    if new_brand is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    previous_brand_id = branch.brand_id
    session.execute(select(Branch.id).where(Branch.id == branch.id).with_for_update())
    session.execute(
        delete(BrandMembershipBranch).where(
            BrandMembershipBranch.branch_id == branch.id
        )
    )
    branch.brand_id = new_brand.id
    record_event(
        session,
        "admin.catalog.branch_brand_changed",
        actor_user_id=admin.id,
        details={
            "branch_id": str(branch.id),
            "previous_brand_id": str(previous_brand_id),
            "new_brand_id": str(new_brand.id),
        },
    )
    session.flush()
    session.expire(branch, ["brand"])
    return _branch_response(session, _get_branch(session, branch.id))


@router.get("/branches", response_model=list[BranchResponse])
def list_public_branches(
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    brand_id: uuid.UUID | None = None,
    city: str | None = Query(default=None, max_length=120),
    district: str | None = Query(default=None, max_length=120),
) -> list[BranchResponse]:
    allow_test_data = _test_catalog_enabled(session)
    conditions = _public_catalog_conditions(allow_test_data)
    if brand_id is not None:
        conditions.append(Branch.brand_id == brand_id)
    if isinstance(city, str) and city.strip():
        conditions.append(Branch.city.ilike(_contains_pattern(city), escape="\\"))
    if isinstance(district, str) and district.strip():
        conditions.append(
            Branch.district.ilike(_contains_pattern(district), escape="\\")
        )
    branches = list(
        session.scalars(
            select(Branch)
            .join(Brand, Brand.id == Branch.brand_id)
            .join(Store, Store.id == Branch.store_id)
            .options(joinedload(Branch.store))
            .where(*conditions)
            .order_by(Brand.name, Branch.name)
            .offset(offset)
            .limit(limit)
        )
    )
    coordinates = _branch_coordinates(session, [row.id for row in branches])
    return [
        _branch_response(
            session,
            row,
            allow_test_data=allow_test_data,
            coordinates=coordinates.get(row.id),
        )
        for row in branches
    ]


@router.get("/brands", response_model=list[PublicBrandResponse])
def list_public_brands(
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[PublicBrandResponse]:
    allow_test_data = _test_catalog_enabled(session)
    branch_conditions = [
        Branch.review_status == "approved",
        Store.is_active.is_(True),
    ]
    brand_conditions = [
        Brand.review_status == "approved",
        Brand.is_active.is_(True),
    ]
    if not allow_test_data:
        brand_conditions.append(Brand.is_test_data.is_(False))
        branch_conditions.extend(
            [Branch.is_test_data.is_(False), Branch.test_data_retired.is_(False)]
        )
    else:
        branch_conditions.append(
            or_(
                Branch.is_test_data.is_(False),
                Branch.test_data_retired.is_(False),
            )
        )
    branch_count = (
        select(func.count(Branch.id))
        .join(Store, Store.id == Branch.store_id)
        .where(Branch.brand_id == Brand.id, *branch_conditions)
        .correlate(Brand)
        .scalar_subquery()
    )
    rows = session.execute(
        select(
            Brand.id,
            Brand.name,
            Brand.description,
            Brand.logo_url,
            branch_count.label("branch_count"),
        )
        .where(*brand_conditions)
        .order_by(Brand.name, Brand.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    return [
        PublicBrandResponse(
            id=row["id"],
            name=row["name"],
            description=row["description"],
            logo_url=row["logo_url"],
            branch_count=int(row["branch_count"] or 0),
        )
        for row in rows
    ]


@router.get("/branches/{branch_id}/status", response_model=BranchStatusResponse)
def get_public_branch_status(
    branch_id: uuid.UUID, session: Session = Depends(get_db)
) -> BranchStatusResponse:
    branch = _get_branch(session, branch_id)
    if not _branch_is_public(session, branch):
        raise HTTPException(status_code=404, detail="Branch not found.")
    return _branch_status(session, branch)


@router.get("/catalog/search", response_model=CatalogSearchResponse)
def search_public_catalog(
    q: str | None = Query(default=None, max_length=160),
    session: Session = Depends(get_db),
    latitude: float | None = Query(default=None, ge=-90, le=90),
    longitude: float | None = Query(default=None, ge=-180, le=180),
    radius_m: int = Query(default=10000, ge=100, le=50000),
    limit: int = Query(default=20, ge=1, le=50),
    city: str | None = Query(default=None, max_length=120),
    district: str | None = Query(default=None, max_length=120),
    browse: bool = Query(default=False),
    max_price: Decimal | None = Query(
        default=None,
        gt=0,
        max_digits=10,
        decimal_places=3,
    ),
    price_currency: str = Query(default="JOD", pattern=r"^[A-Z]{3}$"),
) -> CatalogSearchResponse:
    allow_test_data = _test_catalog_enabled(session)
    normalized_query = " ".join((q or "").split())
    price_constraint = _parse_price_constraint(normalized_query)
    if (latitude is None) != (longitude is None):
        raise HTTPException(
            status_code=422,
            detail="Latitude and longitude must be provided together.",
        )
    if not normalized_query and latitude is None and browse is not True:
        raise HTTPException(
            status_code=422,
            detail="A query, location, or explicit catalog browse is required.",
        )

    searchable_fields = tuple(
        func.regexp_replace(
            func.translate(field, _ARABIC_SEARCH_FROM, _ARABIC_SEARCH_TO),
            arabic_search.TASHKEEL_SQL_PATTERN,
            "",
            "g",
        )
        for field in (
            Item.name,
            Item.description,
            Category.name,
            Menu.name,
            Branch.name,
            Branch.address,
            Branch.city,
            Branch.district,
            Brand.name,
            Brand.description,
        )
    )
    if price_constraint is None:
        escaped_terms = _expanded_search_terms(normalized_query)
    else:
        # An explicit price constraint defines the result set; the
        # remaining words do not filter the catalog rows.
        escaped_terms = []
    match_terms = [
        field.ilike(_contains_pattern(term), escape="\\")
        for term in escaped_terms
        for field in searchable_fields
    ]
    conditions = _public_catalog_conditions(allow_test_data) + [
        Menu.is_active.is_(True),
        Category.is_active.is_(True),
        Item.is_active.is_(True),
    ]
    if isinstance(city, str) and city.strip():
        conditions.append(Branch.city.ilike(_contains_pattern(city), escape="\\"))
    if isinstance(district, str) and district.strip():
        conditions.append(
            Branch.district.ilike(_contains_pattern(district), escape="\\")
        )
    if isinstance(max_price, Decimal):
        conditions.append(BranchItem.price <= max_price)
        conditions.append(BranchItem.currency == price_currency)
    if price_constraint is not None:
        if price_constraint[0] == "between":
            _, low, high = price_constraint
            conditions.append(BranchItem.price > low)
            conditions.append(BranchItem.price < high)
        else:
            price_op, price_value = price_constraint
            if price_op == "<":
                conditions.append(BranchItem.price < price_value)
            else:
                conditions.append(BranchItem.price > price_value)
    # Catalog availability only. Branch closure/test status is resolved into
    # ``is_orderable`` after the rows are fetched, so item availability itself
    # never changes because a branch is closed.
    branch_item_available = BranchItem.is_available
    if match_terms:
        conditions.append(or_(*match_terms))
    else:
        conditions.append(branch_item_available.is_(True))
    distance_m = None
    if latitude is not None and longitude is not None:
        branch_geography = cast(Branch.location, Geography(srid=4326))
        search_point = cast(
            func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326),
            Geography(srid=4326),
        )
        distance_m = func.ST_Distance(branch_geography, search_point)
        conditions.extend(
            (
                Branch.location.is_not(None),
                func.ST_DWithin(branch_geography, search_point, radius_m),
            )
        )
    delivery_available = (
        case(
            (
                and_(
                    Branch.is_test_data.is_(True),
                    Branch.test_service_status != "open",
                ),
                False,
            ),
            (Branch.delivery_enabled.is_(False), False),
            (Branch.delivery_radius_m.is_(None), cast(None, Boolean)),
            (distance_m <= Branch.delivery_radius_m, True),
            else_=False,
        )
        if distance_m is not None
        else cast(None, Boolean)
    )

    statement = (
        select(
            Brand.id.label("brand_id"),
            Brand.name.label("brand_name"),
            Branch.id.label("branch_id"),
            Branch.name.label("branch_name"),
            Branch.address,
            Branch.city.label("branch_city"),
            Branch.district.label("branch_district"),
            Branch.timezone_name,
            Branch.is_test_data,
            Branch.test_service_status.label("branch_service_status"),
            Branch.delivery_radius_m,
            Branch.delivery_fee,
            case(
                (Branch.delivery_fee.is_not(None), "JOD"),
                else_=None,
            ).label("delivery_fee_currency"),
            delivery_available.label("delivery_available"),
            Menu.id.label("menu_id"),
            Menu.name.label("menu_name"),
            Category.id.label("category_id"),
            Category.name.label("category_name"),
            Item.id.label("item_id"),
            Item.name.label("item_name"),
            Item.description,
            Item.image_url,
            BranchItem.price,
            BranchItem.currency,
            branch_item_available.label("is_available"),
            (
                distance_m.label("distance_m")
                if distance_m is not None
                else cast(None, Float).label("distance_m")
            ),
        )
        .join(Branch, Branch.brand_id == Brand.id)
        .join(Store, Store.id == Branch.store_id)
        .join(Menu, Menu.branch_id == Branch.id)
        .join(Category, Category.menu_id == Menu.id)
        .join(Item, Item.category_id == Category.id)
        .join(
            BranchItem,
            and_(
                BranchItem.item_id == Item.id,
                BranchItem.branch_id == Branch.id,
            ),
        )
        .where(*conditions)
    )
    normalized_item_name = func.regexp_replace(
        func.translate(Item.name, _ARABIC_SEARCH_FROM, _ARABIC_SEARCH_TO),
        arabic_search.TASHKEEL_SQL_PATTERN,
        "",
        "g",
    )
    exact_term = _normalize_exact_text(normalized_query.strip()) if normalized_query else ""
    exact_match = (
        normalized_item_name == exact_term
        if exact_term
        else cast(False, Boolean)
    )
    if distance_m is not None:
        statement = statement.order_by(
            exact_match.desc(),
            branch_item_available.desc(),
            distance_m,
            Brand.name,
            Item.name,
        )
    else:
        statement = statement.order_by(
            exact_match.desc(),
            branch_item_available.desc(),
            Brand.name,
            Branch.name,
            Item.name,
        )
    # Fetch a wider candidate set so relevance ranking can promote items that
    # the database's availability/brand/name ordering would otherwise bury.
    # Pagination is still applied afterwards (slice to ``limit``).
    candidate_limit = min(max(limit * 4, limit), 200)
    rows = session.execute(statement.limit(candidate_limit)).mappings()
    result_rows = list(rows)
    # Resolve branch orderability for the fetched page in a fixed number of
    # queries (branches + hours + exceptions), never one query per row.
    branch_ids = {row["branch_id"] for row in result_rows}
    branches = (
        list(session.scalars(select(Branch).where(Branch.id.in_(branch_ids))))
        if branch_ids
        else []
    )
    open_states = evaluate_branch_open_states(session, branches)
    branch_by_id = {branch.id: branch for branch in branches}
    result_rows = [
        {
            **dict(row),
            "is_orderable": bool(row["is_available"])
            and branch_accepts_orders(
                branch_by_id[row["branch_id"]], open_states[row["branch_id"]]
            ),
        }
        for row in result_rows
    ]
    # Re-rank by relevance so exact/partial name matches are not buried behind
    # alphabetical or availability-only ordering. Normalization is already applied
    # symmetrically in SQL (translate + diacritic stripping); this only reorders
    # the already-retrieved rows.
    if normalized_query and result_rows and price_constraint is None:
        _q_norm = arabic_search.normalize_arabic(normalized_query or "")
        _q_tokens = _expanded_search_terms(normalized_query)
        # Normalization makes ة/ه and the hamza forms equal so a tolerant search
        # finds both spellings; this raw form keeps the spelling the customer
        # actually typed ranking first (وجبة vs وجبه).
        _q_raw = (normalized_query or "").strip().casefold()

        def _row_text(row: object, key: str) -> str:
            return str(row.get(key) or "") if hasattr(row, "get") else ""

        # A dish query is headed by its main food word (شاورما دجاج -> شاورما).
        # Rows must match that word in the item or category name. Without this,
        # "دجاج" matched rice dishes and a chicken dish appeared under sweets.
        # An exact item-name query targets that item directly: keep its rows
        # even when a category token would otherwise filter it out.
        primary_term = _q_tokens[0] if _q_tokens else ""
        exact_name_rows = [
            row
            for row in result_rows
            if _q_norm
            and arabic_search.normalize_arabic(_row_text(row, "item_name")) == _q_norm
        ]
        if exact_name_rows and len(_q_tokens) <= 1:
            # Single-word exact queries are narrow. Multi-word exact names
            # must keep other primary-term matches for relevance ranking
            # (e.g. "برغر دجاج" exact item must not drop "برغر"/description
            # matches that the ranking contract expects to remain).
            result_rows = exact_name_rows
        else:
            strict_rows = [
                row
                for row in result_rows
                if primary_term
                and (
                    primary_term
                    in arabic_search.normalize_arabic(_row_text(row, "item_name"))
                    or primary_term
                    in arabic_search.normalize_arabic(_row_text(row, "category_name"))
                )
            ]
            # Allow rows that fully match the expanded query terms in searchable
            # text (e.g. all tokens appear in description) so ranking tests keep
            # the intended candidates. This avoids false negatives like the
            # multi-word ranking test case.
            if strict_rows:
                if len(_q_tokens) >= 2:
                    token_match_rows = [
                        row
                        for row in result_rows
                        if all(
                            token
                            in (
                                arabic_search.normalize_arabic(_row_text(row, "item_name"))
                                + " "
                                + arabic_search.normalize_arabic(_row_text(row, "description"))
                                + " "
                                + arabic_search.normalize_arabic(_row_text(row, "category_name"))
                                + " "
                                + arabic_search.normalize_arabic(_row_text(row, "brand_name"))
                                + " "
                                + arabic_search.normalize_arabic(_row_text(row, "branch_name"))
                            )
                            for token in _q_tokens
                        )
                    ]
                    result_rows = strict_rows + [
                        row for row in token_match_rows if row not in strict_rows
                    ]
                else:
                    result_rows = strict_rows

        def _relevance_score(row: object) -> int:
            name = _row_text(row, "item_name")
            desc = _row_text(row, "description")
            category = _row_text(row, "category_name")
            norm_name = arabic_search.normalize_arabic(name)
            norm_desc = arabic_search.normalize_arabic(desc)
            norm_category = arabic_search.normalize_arabic(category)
            score = 0
            if _q_norm and norm_name == _q_norm:
                score += 100
            if _q_norm and _q_norm in norm_name:
                score += 50
            if _q_raw and _q_raw in name.casefold():
                score += 20
            for token in _q_tokens:
                if token in norm_name:
                    score += 10
                if token in norm_category:
                    score += 15
                if token in norm_desc:
                    score += 3
            # Availability is intentionally NOT part of the score; it is only a
            # tie-break (see sort key below) so a less relevant but available item
            # can never outrank a more relevant unavailable one.
            return score

        result_rows.sort(
            key=lambda row: (
                -_relevance_score(row),
                0 if (row.get("is_available") if hasattr(row, "get") else False) else 1,
                str(row.get("item_name") if hasattr(row, "get") else ""),
                str(row.get("item_id") if hasattr(row, "get") else ""),
            )
        )
    # Apply the documented page size to every search shape: browser-only,
    # location-only and ranked text queries. The wider candidate fetch above is
    # only an input to relevance ranking; it must never leak into the response.
    result_rows = result_rows[:limit]
    return CatalogSearchResponse(
        query=normalized_query,
        results=[CatalogSearchResult.model_validate(row) for row in result_rows],
    )


@router.get("/branches/{branch_id}/profile", response_model=BranchResponse)
def get_branch_profile(
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    branch = _get_branch(session, branch_id)
    if not _branch_is_public(session, branch):
        _require_branch_permission(session, user, branch.id, "store.profile.read")
    return _branch_response(session, branch)


@router.get("/branches/{branch_id}/menus", response_model=list[MenuResponse])
def list_branch_menus(
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[MenuResponse]:
    branch = _get_branch(session, branch_id)
    public = _branch_is_public(session, branch)
    if not public:
        _require_branch_permission(session, user, branch.id, "menu.read")
    menus = session.scalars(
        select(Menu)
        .where(Menu.branch_id == branch.id)
        .order_by(Menu.sort_order, Menu.name)
    )
    return [MenuResponse.model_validate(row, from_attributes=True) for row in menus]


@router.get(
    "/branches/{branch_id}/manage/opening-hours",
    response_model=list[OpeningHourResponse],
)
def list_managed_opening_hours(
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[OpeningHourResponse]:
    branch = _require_branch_permission(session, user, branch_id, "store.profile.read")
    hours = session.scalars(
        select(BranchOpeningHour)
        .where(BranchOpeningHour.branch_id == branch.id)
        .order_by(
            BranchOpeningHour.day_of_week,
            BranchOpeningHour.opens_at,
        )
    )
    return [
        OpeningHourResponse.model_validate(row, from_attributes=True) for row in hours
    ]


@router.get(
    "/branches/{branch_id}/menus/{menu_id}/catalog",
    response_model=MenuCatalogResponse,
)
def get_managed_menu_catalog(
    branch_id: uuid.UUID,
    menu_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MenuCatalogResponse:
    branch = _require_branch_permission(session, user, branch_id, "menu.read")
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
    categories = []
    for category in sorted(menu.categories, key=lambda row: (row.sort_order, row.name)):
        items = []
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


@router.get("/branches/{branch_id}/menu", response_model=list[PublicMenuResponse])
def get_public_branch_menu(
    branch_id: uuid.UUID, session: Session = Depends(get_db)
) -> list[PublicMenuResponse]:
    branch = _get_branch(session, branch_id)
    if not _branch_is_public(session, branch):
        raise HTTPException(status_code=404, detail="Branch not found.")
    open_state = evaluate_branch_open_state(session, branch)
    menus = list(
        session.scalars(
            select(Menu)
            .options(
                selectinload(Menu.categories)
                .selectinload(Category.items)
                .selectinload(Item.branch_prices)
            )
            .where(Menu.branch_id == branch.id, Menu.is_active.is_(True))
            .order_by(Menu.sort_order, Menu.name)
        )
    )
    result: list[PublicMenuResponse] = []
    for menu in menus:
        categories: list[PublicCategoryResponse] = []
        for category in sorted(
            menu.categories, key=lambda row: (row.sort_order, row.name)
        ):
            if not category.is_active:
                continue
            items: list[PublicItemResponse] = []
            for item in sorted(
                category.items, key=lambda row: (row.sort_order, row.name)
            ):
                if not item.is_active:
                    continue
                branch_price = next(
                    (row for row in item.branch_prices if row.branch_id == branch.id),
                    None,
                )
                if branch_price is None:
                    continue
                items.append(
                    PublicItemResponse(
                        id=item.id,
                        name=item.name,
                        description=item.description,
                        image_url=item.image_url,
                        price=branch_price.price,
                        currency=branch_price.currency,
                        is_available=branch_price.is_available,
                        is_orderable=branch_price.is_available
                        and branch_accepts_orders(branch, open_state),
                        is_test_data=branch.is_test_data,
                    )
                )
            categories.append(
                PublicCategoryResponse(id=category.id, name=category.name, items=items)
            )
        result.append(
            PublicMenuResponse(
                id=menu.id,
                name=menu.name,
                categories=categories,
                branch_is_open=open_state.is_open,
            )
        )
    return result


@router.patch("/branches/{branch_id}/profile", response_model=BranchResponse)
def update_branch_profile(
    branch_id: uuid.UUID,
    body: BranchProfileUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    branch = _require_branch_permission(
        session, user, branch_id, "store.profile.manage"
    )
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(branch, key, value.strip() if isinstance(value, str) else value)
    session.flush()
    return _branch_response(session, branch)


@router.put("/branches/{branch_id}/location", response_model=BranchResponse)
def update_branch_location(
    branch_id: uuid.UUID,
    body: BranchLocationUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    branch = _require_branch_permission(
        session, user, branch_id, "store.profile.manage"
    )
    branch.location = WKTElement(f"POINT({body.longitude} {body.latitude})", srid=4326)
    session.flush()
    return _branch_response(session, branch)


@router.patch("/branches/{branch_id}/settings", response_model=BranchResponse)
def update_branch_settings(
    branch_id: uuid.UUID,
    body: BranchSettingsUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    branch = _require_branch_permission(
        session, user, branch_id, "store.settings.manage"
    )
    updates = body.model_dump(exclude_unset=True)
    if "timezone_name" in updates and updates["timezone_name"] is None:
        raise HTTPException(status_code=422, detail="Timezone cannot be null.")
    for key, value in updates.items():
        setattr(branch, key, value)
    session.flush()
    return _branch_response(session, branch)


@router.patch("/branches/{branch_id}/closure", response_model=BranchStatusResponse)
def update_branch_closure(
    branch_id: uuid.UUID,
    body: BranchClosureUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchStatusResponse:
    branch = _require_branch_permission(
        session, user, branch_id, "store.settings.manage"
    )
    branch.temporarily_closed_until = body.closed_until
    branch.temporary_closure_reason = body.reason if body.closed_until else None
    session.flush()
    record_event(
        session,
        "store.branch.closure_updated",
        actor_user_id=user.id,
        details={
            "branch_id": str(branch.id),
            "temporarily_closed_until": (
                body.closed_until.isoformat() if body.closed_until else None
            ),
        },
    )
    return _branch_status(session, branch)


@router.post(
    "/branches/{branch_id}/opening-hours",
    response_model=OpeningHourResponse,
    status_code=201,
)
def create_opening_hour(
    branch_id: uuid.UUID,
    body: OpeningHourCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OpeningHourResponse:
    branch = _require_branch_permission(
        session, user, branch_id, "store.settings.manage"
    )
    hour = BranchOpeningHour(branch_id=branch.id, **body.model_dump())
    session.add(hour)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="This opening-hours interval already exists."
        ) from exc
    return OpeningHourResponse.model_validate(hour, from_attributes=True)


@router.patch(
    "/branches/{branch_id}/opening-hours/{hour_id}",
    response_model=OpeningHourResponse,
)
def update_opening_hour(
    branch_id: uuid.UUID,
    hour_id: uuid.UUID,
    body: OpeningHourUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OpeningHourResponse:
    branch = _require_branch_permission(
        session, user, branch_id, "store.settings.manage"
    )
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
            status_code=422,
            detail="Opening and closing times must differ.",
        )
    for key, value in updates.items():
        setattr(hour, key, value)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="This opening-hours interval already exists."
        ) from exc
    return OpeningHourResponse.model_validate(hour, from_attributes=True)


@router.get(
    "/branches/{branch_id}/opening-hours",
    response_model=list[OpeningHourResponse],
)
def list_opening_hours(
    branch_id: uuid.UUID,
    session: Session = Depends(get_db),
) -> list[OpeningHourResponse]:
    branch = _get_branch(session, branch_id)
    if not _branch_is_public(session, branch):
        raise HTTPException(status_code=404, detail="Branch not found.")
    test_data_hours = branch.is_test_data and _test_catalog_enabled(session)
    hours = session.scalars(
        select(BranchOpeningHour)
        .where(
            BranchOpeningHour.branch_id == branch.id,
            BranchOpeningHour.is_active.is_(True),
            or_(
                BranchOpeningHour.verification_status == "confirmed",
                and_(
                    test_data_hours,
                    BranchOpeningHour.source.like("test_fixture%"),
                    BranchOpeningHour.verification_status == "proposed",
                ),
            ),
        )
        .order_by(
            BranchOpeningHour.day_of_week,
            BranchOpeningHour.opens_at,
        )
    )
    return [
        OpeningHourResponse.model_validate(row, from_attributes=True) for row in hours
    ]


@router.post(
    "/branches/{branch_id}/menus", response_model=MenuResponse, status_code=201
)
def create_menu(
    branch_id: uuid.UUID,
    body: MenuCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MenuResponse:
    branch = _require_branch_permission(session, user, branch_id, "menu.manage")
    menu = Menu(branch_id=branch.id, **body.model_dump())
    session.add(menu)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="A menu with this name already exists."
        ) from exc
    return MenuResponse.model_validate(menu, from_attributes=True)


@router.patch("/branches/{branch_id}/menus/{menu_id}", response_model=MenuResponse)
def update_menu(
    branch_id: uuid.UUID,
    menu_id: uuid.UUID,
    body: MenuUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MenuResponse:
    branch = _require_branch_permission(session, user, branch_id, "menu.manage")
    menu = session.scalar(
        select(Menu)
        .where(Menu.id == menu_id, Menu.branch_id == branch.id)
        .with_for_update()
    )
    if menu is None:
        raise HTTPException(status_code=404, detail="Menu not found.")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(menu, key, value)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="A menu with this name already exists."
        ) from exc
    return MenuResponse.model_validate(menu, from_attributes=True)


@router.post(
    "/branches/{branch_id}/menus/{menu_id}/categories",
    response_model=CategoryResponse,
    status_code=201,
)
def create_category(
    branch_id: uuid.UUID,
    menu_id: uuid.UUID,
    body: CategoryCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CategoryResponse:
    branch = _require_branch_permission(session, user, branch_id, "menu.manage")
    menu = session.scalar(
        select(Menu).where(Menu.id == menu_id, Menu.branch_id == branch.id)
    )
    if menu is None:
        raise HTTPException(status_code=404, detail="Menu not found.")
    category = Category(menu_id=menu.id, **body.model_dump())
    session.add(category)
    session.flush()
    return CategoryResponse.model_validate(category, from_attributes=True)


@router.patch(
    "/branches/{branch_id}/categories/{category_id}",
    response_model=CategoryResponse,
)
def update_category(
    branch_id: uuid.UUID,
    category_id: uuid.UUID,
    body: CategoryUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> CategoryResponse:
    branch = _require_branch_permission(session, user, branch_id, "menu.manage")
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
    session.flush()
    return CategoryResponse.model_validate(category, from_attributes=True)


@router.post(
    "/branches/{branch_id}/categories/{category_id}/items",
    response_model=ItemResponse,
    status_code=201,
)
def create_item(
    branch_id: uuid.UUID,
    category_id: uuid.UUID,
    body: ItemCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ItemResponse:
    branch = _require_branch_permission(session, user, branch_id, "menu.manage")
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
    session.add(item)
    session.flush()
    return ItemResponse.model_validate(item, from_attributes=True)


@router.patch("/branches/{branch_id}/items/{item_id}", response_model=ItemResponse)
def update_item(
    branch_id: uuid.UUID,
    item_id: uuid.UUID,
    body: ItemUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ItemResponse:
    branch = _require_branch_permission(session, user, branch_id, "menu.manage")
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
    session.flush()
    return ItemResponse.model_validate(item, from_attributes=True)


@router.put(
    "/branches/{branch_id}/items/{item_id}/price",
    response_model=BranchItemResponse,
)
def set_branch_item_price(
    branch_id: uuid.UUID,
    item_id: uuid.UUID,
    body: BranchItemUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchItemResponse:
    branch = _require_branch_permission(session, user, branch_id, "menu.manage")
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
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="The branch price could not be saved."
        ) from exc
    return BranchItemResponse.model_validate(branch_item, from_attributes=True)


@router.post(
    "/stores/{store_id}/branches",
    response_model=BranchResponse,
    status_code=201,
)
def create_store_branch(
    store_id: uuid.UUID,
    body: StoreBranchCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    store = session.scalar(select(Store).where(Store.id == store_id))
    if store is None:
        raise HTTPException(status_code=404, detail="Store not found.")
    if not store.is_active:
        raise HTTPException(status_code=403, detail="Store is not active.")

    # Authorization: reuse existing store.settings.manage (owner-only).
    try:
        require_store_permission(session, user, store_id, "store.settings.manage")
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=403, detail="Insufficient permissions."
        ) from exc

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
    session.add(branch)
    session.flush()

    record_event(
        session,
        "admin.catalog.branch_created",
        actor_user_id=user.id,
        details={
            "store_id": str(store.id),
            "branch_id": str(branch.id),
            "brand_id": str(brand.id),
        },
    )
    return _branch_response(session, branch)


@router.get(
    "/branches/{branch_id}/opening-hours/exceptions",
    response_model=list[OpeningHourExceptionResponse],
)
def list_opening_hour_exceptions(
    branch_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> list[OpeningHourExceptionResponse]:
    branch = _require_branch_permission(
        session, user, branch_id, "store.settings.manage"
    )
    rows = session.scalars(
        select(BranchOpeningHourException)
        .where(BranchOpeningHourException.branch_id == branch.id)
        .order_by(BranchOpeningHourException.exception_date)
    )
    return [
        OpeningHourExceptionResponse.model_validate(row, from_attributes=True)
        for row in rows
    ]


@router.post(
    "/branches/{branch_id}/opening-hours/exceptions",
    response_model=OpeningHourExceptionResponse,
    status_code=201,
)
def create_opening_hour_exception(
    branch_id: uuid.UUID,
    body: OpeningHourExceptionCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OpeningHourExceptionResponse:
    branch = _require_branch_permission(
        session, user, branch_id, "store.settings.manage"
    )
    exception = BranchOpeningHourException(
        branch_id=branch.id,
        exception_date=body.exception_date,
        is_closed=body.is_closed,
        opens_at=body.opens_at,
        closes_at=body.closes_at,
        reason=body.reason,
    )
    session.add(exception)
    try:
        session.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail="An opening-hours exception already exists for this date.",
        ) from exc
    return OpeningHourExceptionResponse.model_validate(exception, from_attributes=True)


@router.patch(
    "/branches/{branch_id}/opening-hours/exceptions/{exception_id}",
    response_model=OpeningHourExceptionResponse,
)
def update_opening_hour_exception(
    branch_id: uuid.UUID,
    exception_id: uuid.UUID,
    body: OpeningHourExceptionUpdateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OpeningHourExceptionResponse:
    branch = _require_branch_permission(
        session, user, branch_id, "store.settings.manage"
    )
    exception = session.scalar(
        select(BranchOpeningHourException)
        .where(
            BranchOpeningHourException.id == exception_id,
            BranchOpeningHourException.branch_id == branch.id,
        )
        .with_for_update()
    )
    if exception is None:
        raise HTTPException(
            status_code=404, detail="Opening-hours exception not found."
        )
    updates = body.model_dump(exclude_unset=True)
    if "is_closed" in updates and updates["is_closed"] is None:
        raise HTTPException(status_code=422, detail="is_closed cannot be null.")
    is_closed = updates.get("is_closed", exception.is_closed)
    if is_closed:
        opens_at = None
        closes_at = None
    else:
        opens_at = updates.get("opens_at", exception.opens_at)
        closes_at = updates.get("closes_at", exception.closes_at)
        try:
            validate_exception_interval(is_closed, opens_at, closes_at)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    exception.is_closed = is_closed
    exception.opens_at = opens_at
    exception.closes_at = closes_at
    if "reason" in updates:
        exception.reason = updates["reason"]
    session.flush()
    return OpeningHourExceptionResponse.model_validate(exception, from_attributes=True)


def _membership_branch_ids(
    session: Session, membership_id: uuid.UUID
) -> list[uuid.UUID]:
    return list(
        session.scalars(
            select(BrandMembershipBranch.branch_id)
            .where(BrandMembershipBranch.brand_membership_id == membership_id)
            .order_by(BrandMembershipBranch.branch_id)
        )
    )


def _brand_membership_response(
    session: Session, membership: BrandMembership
) -> BrandMembershipResponse:
    return BrandMembershipResponse(
        id=membership.id,
        brand_id=membership.brand_id,
        user_id=membership.user_id,
        role_key=membership.role_key,
        status=membership.status,
        branch_ids=_membership_branch_ids(session, membership.id),
        created_at=membership.created_at,
    )


def _validated_scope_branch_ids(
    session: Session, brand_id: uuid.UUID, branch_ids: list[uuid.UUID] | None
) -> list[uuid.UUID]:
    unique_ids = list(dict.fromkeys(branch_ids or []))
    if not unique_ids:
        return []
    found = set(
        session.scalars(
            select(Branch.id).where(
                Branch.id.in_(unique_ids), Branch.brand_id == brand_id
            )
        )
    )
    if found != set(unique_ids):
        raise HTTPException(
            status_code=422,
            detail="Every scoped branch must belong to this brand.",
        )
    return unique_ids


@admin_router.get(
    "/brands/{brand_id}/memberships",
    response_model=list[BrandMembershipResponse],
)
def list_brand_memberships(
    brand_id: uuid.UUID,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[BrandMembershipResponse]:
    del admin
    if session.scalar(select(Brand.id).where(Brand.id == brand_id)) is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    memberships = session.scalars(
        select(BrandMembership)
        .where(BrandMembership.brand_id == brand_id)
        .order_by(BrandMembership.created_at, BrandMembership.id)
    )
    return [_brand_membership_response(session, row) for row in memberships]


@admin_router.post(
    "/brands/{brand_id}/memberships",
    response_model=BrandMembershipResponse,
    status_code=201,
)
def create_brand_membership(
    brand_id: uuid.UUID,
    body: BrandMembershipCreateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> BrandMembershipResponse:
    brand = session.scalar(select(Brand).where(Brand.id == brand_id).with_for_update())
    if brand is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    if session.scalar(select(User.id).where(User.id == body.user_id)) is None:
        raise HTTPException(status_code=404, detail="User not found.")
    if (
        session.scalar(
            select(BrandMembership.id).where(
                BrandMembership.brand_id == brand.id,
                BrandMembership.user_id == body.user_id,
            )
        )
        is not None
    ):
        raise HTTPException(
            status_code=409,
            detail="This user already has a membership for the brand.",
        )
    scoped_branch_ids = _validated_scope_branch_ids(session, brand.id, body.branch_ids)
    membership = BrandMembership(
        brand_id=brand.id,
        user_id=body.user_id,
        role_key=body.role_key,
        status="active",
    )
    session.add(membership)
    session.flush()
    for branch_id in scoped_branch_ids:
        session.add(
            BrandMembershipBranch(
                brand_membership_id=membership.id,
                brand_id=brand.id,
                branch_id=branch_id,
            )
        )
    record_event(
        session,
        "admin.brand.membership_granted",
        actor_user_id=admin.id,
        details={
            "brand_id": str(brand.id),
            "membership_id": str(membership.id),
            "role_key": membership.role_key,
            "branch_ids": [str(value) for value in scoped_branch_ids],
        },
    )
    session.flush()
    return _brand_membership_response(session, membership)


@admin_router.patch(
    "/brands/{brand_id}/memberships/{membership_id}",
    response_model=BrandMembershipResponse,
)
def update_brand_membership(
    brand_id: uuid.UUID,
    membership_id: uuid.UUID,
    body: BrandMembershipUpdateRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> BrandMembershipResponse:
    membership = session.scalar(
        select(BrandMembership)
        .where(
            BrandMembership.id == membership_id,
            BrandMembership.brand_id == brand_id,
        )
        .with_for_update()
    )
    if membership is None:
        raise HTTPException(status_code=404, detail="Membership not found.")
    updates = body.model_dump(exclude_unset=True)
    if "role_key" in updates:
        if updates["role_key"] is None:
            raise HTTPException(status_code=422, detail="Role cannot be null.")
        membership.role_key = updates["role_key"]
    if "status" in updates:
        if updates["status"] is None:
            raise HTTPException(status_code=422, detail="Status cannot be null.")
        membership.status = updates["status"]
    if "branch_ids" in updates:
        scoped_branch_ids = _validated_scope_branch_ids(
            session, brand_id, updates["branch_ids"]
        )
        session.execute(
            delete(BrandMembershipBranch).where(
                BrandMembershipBranch.brand_membership_id == membership.id
            )
        )
        for branch_id in scoped_branch_ids:
            session.add(
                BrandMembershipBranch(
                    brand_membership_id=membership.id,
                    brand_id=brand_id,
                    branch_id=branch_id,
                )
            )
    record_event(
        session,
        "admin.brand.membership_updated",
        actor_user_id=admin.id,
        details={
            "brand_id": str(brand_id),
            "membership_id": str(membership.id),
            "fields": sorted(updates),
        },
    )
    session.flush()
    return _brand_membership_response(session, membership)


@router.get("/brands/{brand_id}/manage/branches", response_model=list[BranchResponse])
def list_managed_brand_branches(
    brand_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
) -> list[BranchResponse]:
    if session.scalar(select(Brand.id).where(Brand.id == brand_id)) is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    try:
        require_brand_permission(session, user, brand_id, "store.profile.read")
    except AuthorizationDenied as exc:
        raise HTTPException(
            status_code=403, detail="Insufficient permissions."
        ) from exc
    statement = (
        select(Branch)
        .options(joinedload(Branch.store))
        .where(Branch.brand_id == brand_id)
    )
    if user.global_role is None or user.global_role.key != "admin":
        membership_id = session.scalar(
            select(BrandMembership.id).where(
                BrandMembership.brand_id == brand_id,
                BrandMembership.user_id == user.id,
                BrandMembership.status == "active",
            )
        )
        if membership_id is not None:
            scoped_branch_ids = _membership_branch_ids(session, membership_id)
            if scoped_branch_ids:
                statement = statement.where(Branch.id.in_(scoped_branch_ids))
    branches = list(
        session.scalars(
            statement.order_by(Branch.name, Branch.id).offset(offset).limit(limit)
        )
    )
    coordinates = _branch_coordinates(session, [row.id for row in branches])
    return [
        _branch_response(session, row, coordinates=coordinates.get(row.id))
        for row in branches
    ]


router.include_router(admin_router)
