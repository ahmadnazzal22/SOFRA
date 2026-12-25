from __future__ import annotations

import os
import re
import uuid
from datetime import datetime, time, timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.params import Param
from geoalchemy2 import Geography
from geoalchemy2.elements import WKTElement
from sqlalchemy import Boolean, Float, and_, case, cast, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.api.deps import get_admin_user, get_current_user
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
from app.models.catalog_sources import (
    SourceCatalogItem,
    SourceImportBatch,
    SourceMenu,
    SourceRestaurant,
)
from app.models.identity import User
from app.models.stores import Store
from app.schemas.catalog import (
    BranchCreateRequest,
    BranchItemResponse,
    BranchItemUpdateRequest,
    BranchLocationUpdateRequest,
    BranchProfileUpdateRequest,
    BranchResponse,
    BranchReviewRequest,
    BranchSettingsUpdateRequest,
    BrandCreateRequest,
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
    OpeningHourResponse,
    OpeningHourUpdateRequest,
    PublicCategoryResponse,
    PublicItemResponse,
    PublicMenuResponse,
    StoreBranchCreateRequest,
)
from app.schemas.catalog_source import (
    SourceCatalogItemResponse,
    SourceImportBatchResponse,
    SourceMenuReviewResponse,
    SourceRestaurantReviewResponse,
)
from app.services.audit import record_event
from app.services.authorization import AuthorizationDenied, require_store_permission
from app.services.store_provisioning import ProvisioningError, provision_store_roles

router = APIRouter(tags=["catalog"])
admin_router = APIRouter(prefix="/admin", tags=["catalog administration"])


def _query_default(value: Any, default: Any) -> Any:
    """Return the real default when a FastAPI ``Query`` marker reaches a body.

    FastAPI materializes ``Query(...)`` defaults during request handling. When a
    route function is called directly — internal reuse, or a service-level test
    that opens a transaction instead of the HTTP stack — the marker object
    itself arrives, so arithmetic (``limit * 4``) and slicing (``offset + limit``)
    raise ``TypeError``. Normalizing at the top keeps one code path correct for
    both callers instead of making the function depend on how it was invoked.
    """
    # ``Query(...)`` returns a ``fastapi.params.Query`` instance; the marker base
    # class is ``Param`` (``Query`` itself is a factory function, not a type).
    return default if isinstance(value, Param) else value
_ARABIC_SEARCH_FROM = "أإآى"
_ARABIC_SEARCH_TO = "اااي"
_ARABIC_SEARCH_TRANSLATION = str.maketrans(_ARABIC_SEARCH_FROM, _ARABIC_SEARCH_TO)
_SEARCH_SYNONYMS = {
    "shawarma": ("شاورما", "شاورمه"),
    "shawerma": ("شاورما", "شاورمه"),
    "shawrma": ("شاورما", "شاورمه"),
    "shwarma": ("شاورما", "شاورمه"),
    "burger": ("برغر", "برجر"),
    "burgers": ("برغر", "برجر"),
    "fries": ("بطاطا", "بطاطس"),
    "chips": ("بطاطا", "بطاطس"),
    "pizza": ("بيتزا",),
    "mansaf": ("منسف",),
    "falafel": ("فلافل",),
    "hummus": ("حمص",),
    "chicken": ("دجاج",),
    # The catalog's dessert items and their derived category are Arabic-only, so
    # an English dessert request must map onto the Arabic word to match at all.
    "dessert": ("حلويات", "حلوى", "كيك", "دونات"),
    "desserts": ("حلويات", "حلوى", "كيك", "دونات"),
    "beef": ("لحم", "لحمة"),
    "kebab": ("كباب", "كباب"),
    "kabab": ("كباب", "كباب"),
    "kabob": ("كباب", "كباب"),
    "broast": ("بروست", "بروستد"),
    "broasted": ("بروست", "بروستد"),
    "maqluba": ("مقلوبة", "مقلوبه"),
    "maqlooba": ("مقلوبة", "مقلوبه"),
}


def _search_terms(query: str) -> list[str]:
    # Strip Arabic diacritics first so diacritized queries are not split mid-word.
    normalized_query = re.sub(r"[\u064b-\u065f\u0670]", "", query.casefold())
    terms = re.findall(r"\w+", normalized_query, flags=re.UNICODE)
    return terms[:8] or [query.strip()]


def _english_plural_singulars(term: str) -> list[str]:
    """Return plausible English singular forms for a plural search term.

    Catalog names are stored in a single language and script, so a customer
    typing an English plural ("desserts", "cookies") must still match an item
    stored with the singular form. Only plain ASCII alphabetic terms are
    normalized; Arabic and mixed-script terms are left untouched so their
    morphology is never guessed at.
    """
    if not term.isascii() or not term.isalpha() or len(term) < 4:
        return []
    if term.endswith("ss"):
        return []
    singulars: list[str] = []
    if term.endswith("ies") and len(term) > 4:
        singulars.append(f"{term[:-3]}y")
    if term.endswith("s"):
        singulars.append(term[:-1])
    return [singular for singular in singulars if singular]


def _expanded_search_terms(query: str) -> list[str]:
    expanded: list[str] = []
    for term in _search_terms(query):
        variants = [term, *_english_plural_singulars(term)]
        for variant in variants:
            for candidate in (variant, *_SEARCH_SYNONYMS.get(variant, ())):
                normalized = candidate.translate(_ARABIC_SEARCH_TRANSLATION)
                # Strip Arabic diacritics (tashkeel).
                normalized = re.sub(r"[\u064b-\u065f\u0670]", "", normalized)
                if normalized and normalized not in expanded:
                    expanded.append(normalized)
    return expanded[:24]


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
    return session.scalar(text("SELECT current_database()")) == "sofra_test"


def _branch_response(
    session: Session, branch: Branch, *, allow_test_data: bool | None = None
) -> BranchResponse:
    latitude, longitude = session.execute(
        select(func.ST_Y(Branch.location), func.ST_X(Branch.location)).where(
            Branch.id == branch.id
        )
    ).one()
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
        is_active=_branch_is_public(
            session, branch, allow_test_data=allow_test_data
        ),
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
        require_store_permission(session, user, branch.store_id, permission_key)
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


def _branch_is_open_now(branch: Branch, *, now: datetime | None = None) -> bool:
    """Return whether ``branch`` is open at ``now`` using only stored data.

    Test-fixture branches carry an explicit ``test_service_status`` that is the
    authoritative signal for the test catalog. Real branches are only approved
    once at least one active, confirmed opening-hours interval exists, so their
    stored hours are authoritative. A branch with no usable hours is never
    reported as open rather than being guessed at.
    """
    if getattr(branch, "is_test_data", False):
        return branch.test_service_status == "open"

    try:
        reference = now or datetime.now(timezone.utc)
        local = reference.astimezone(ZoneInfo(branch.timezone_name))
    except (ValueError, ZoneInfoNotFoundError):
        return False
    weekday = local.weekday()
    current = local.time()
    for interval in branch.opening_hours:
        if not interval.is_active or interval.verification_status != "confirmed":
            continue
        if interval.day_of_week != weekday:
            continue
        if _within_interval(current, interval.opens_at, interval.closes_at):
            return True
    return False


def _within_interval(current: time, opens_at: time, closes_at: time) -> bool:
    if opens_at <= closes_at:
        return opens_at <= current < closes_at
    # Overnight interval (for example 18:00–02:00) wraps past midnight.
    return current >= opens_at or current < closes_at


def _public_catalog_has_branches(session: Session, allow_test_data: bool) -> bool:
    """Whether any branch is published to the public catalog at all."""
    return (
        session.scalar(
            select(Branch.id)
            .join(Brand, Brand.id == Branch.brand_id)
            .join(Store, Store.id == Branch.store_id)
            .where(*_public_catalog_conditions(allow_test_data))
            .limit(1)
        )
        is not None
    )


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
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[BrandResponse]:
    del admin
    brands = session.scalars(
        select(Brand).order_by(Brand.created_at.desc()).offset(offset).limit(limit)
    )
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
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> list[BranchResponse]:
    del admin
    if session.scalar(select(Brand.id).where(Brand.id == brand_id)) is None:
        raise HTTPException(status_code=404, detail="Brand not found.")
    branches = session.scalars(
        select(Branch)
        .options(joinedload(Branch.store))
        .where(Branch.brand_id == brand_id)
        .order_by(Branch.name, Branch.id)
    )
    return [_branch_response(session, row) for row in branches]


@admin_router.patch("/branches/{branch_id}/review", response_model=BranchResponse)
def review_branch(
    branch_id: uuid.UUID,
    body: BranchReviewRequest,
    admin: User = Depends(get_admin_user),
    session: Session = Depends(get_db),
) -> BranchResponse:
    branch = _get_branch(session, branch_id)
    if body.review_status == "approved":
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


@router.get("/branches", response_model=list[BranchResponse])
def list_public_branches(
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    city: str | None = Query(default=None, max_length=120),
    district: str | None = Query(default=None, max_length=120),
    open_now: bool = Query(default=False),
) -> list[BranchResponse]:
    offset = _query_default(offset, 0)
    limit = _query_default(limit, 50)
    city = _query_default(city, None)
    district = _query_default(district, None)
    open_now = _query_default(open_now, False)
    allow_test_data = _test_catalog_enabled(session)
    conditions = _public_catalog_conditions(allow_test_data)
    if isinstance(city, str) and city.strip():
        conditions.append(Branch.city.ilike(_contains_pattern(city), escape="\\"))
    if isinstance(district, str) and district.strip():
        conditions.append(
            Branch.district.ilike(_contains_pattern(district), escape="\\")
        )
    statement = (
        select(Branch)
        .join(Brand, Brand.id == Branch.brand_id)
        .join(Store, Store.id == Branch.store_id)
        .options(joinedload(Branch.store))
        .where(*conditions)
        .order_by(Brand.name, Branch.name)
    )
    if open_now:
        # Open-ness depends on the branch timezone and stored hours, so it is
        # evaluated in Python; pagination is applied after filtering so a page
        # is never short-changed by closed branches.
        candidates = list(
            session.scalars(
                statement.options(selectinload(Branch.opening_hours))
            )
        )
        branches = [row for row in candidates if _branch_is_open_now(row)]
        branches = branches[offset : offset + limit]
    else:
        branches = list(session.scalars(statement.offset(offset).limit(limit)))
    return [
        _branch_response(session, row, allow_test_data=allow_test_data)
        for row in branches
    ]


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
    q = _query_default(q, None)
    latitude = _query_default(latitude, None)
    longitude = _query_default(longitude, None)
    radius_m = _query_default(radius_m, 10000)
    limit = _query_default(limit, 20)
    city = _query_default(city, None)
    district = _query_default(district, None)
    browse = _query_default(browse, False)
    max_price = _query_default(max_price, None)
    price_currency = _query_default(price_currency, "JOD")
    allow_test_data = _test_catalog_enabled(session)
    normalized_query = " ".join((q or "").split())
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
            r"[\u064b-\u065f\u0670]",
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
    escaped_terms = _expanded_search_terms(normalized_query)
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
    branch_item_available = case(
        (
            and_(
                Branch.is_test_data.is_(True),
                Branch.test_service_status != "open",
            ),
            False,
        ),
        else_=BranchItem.is_available,
    )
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
    if distance_m is not None:
        statement = statement.order_by(
            branch_item_available.desc(), distance_m, Brand.name, Item.name
        )
    else:
        statement = statement.order_by(
            branch_item_available.desc(), Brand.name, Branch.name, Item.name
        )
    # Fetch a wider candidate set so relevance ranking can promote items that
    # the database's availability/brand/name ordering would otherwise bury.
    # Pagination is still applied afterwards (slice to ``limit``).
    candidate_limit = min(max(limit * 4, limit), 200)
    rows = session.execute(statement.limit(candidate_limit)).mappings()
    result_rows = list(rows)
    # Re-rank by relevance so exact/partial name matches are not buried behind
    # alphabetical or availability-only ordering. Normalization is already applied
    # symmetrically in SQL (translate + diacritic stripping); this only reorders
    # the already-retrieved rows.
    if normalized_query and result_rows:
        _q_norm = re.sub(
            r"[\u064b-\u065f\u0670]",
            "",
            (normalized_query or "").translate(_ARABIC_SEARCH_TRANSLATION),
        )
        _q_tokens = _expanded_search_terms(normalized_query)

        def _relevance_score(row: object) -> int:
            name = ""
            desc = ""
            if hasattr(row, "get"):
                name = str(row.get("item_name") or "")
                desc = str(row.get("description") or "")
            norm_name = re.sub(
                r"[\u064b-\u065f\u0670]", "", name.translate(_ARABIC_SEARCH_TRANSLATION)
            )
            norm_desc = re.sub(
                r"[\u064b-\u065f\u0670]", "", desc.translate(_ARABIC_SEARCH_TRANSLATION)
            )
            score = 0
            if _q_norm and norm_name == _q_norm:
                score += 100
            if _q_norm and _q_norm in norm_name:
                score += 50
            for token in _q_tokens:
                if token in norm_name:
                    score += 10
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
        result_rows = result_rows[:limit]
    catalog_available = True
    if not result_rows:
        # Distinguish "no item matched" from "nothing is published yet" so the
        # assistant never tells a customer their search was empty when in fact
        # the whole public catalog is empty.
        catalog_available = _public_catalog_has_branches(session, allow_test_data)
    return CatalogSearchResponse(
        query=normalized_query,
        results=[CatalogSearchResult.model_validate(row) for row in result_rows],
        catalog_available=catalog_available,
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
                        is_available=(
                            branch_price.is_available
                            and (
                                not branch.is_test_data
                                or branch.test_service_status == "open"
                            )
                        ),
                        is_test_data=branch.is_test_data,
                    )
                )
            categories.append(
                PublicCategoryResponse(id=category.id, name=category.name, items=items)
            )
        result.append(
            PublicMenuResponse(id=menu.id, name=menu.name, categories=categories)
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
    branch.timezone_name = body.timezone_name
    session.flush()
    return _branch_response(session, branch)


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


router.include_router(admin_router)
