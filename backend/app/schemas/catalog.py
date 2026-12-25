"""Request/response schemas for the SOFRA catalog API.

Two surfaces share this module:

* the SOFRA administration surface (brand review, branch review, catalog
  search), which may set review status and the verification fields;
* the Restaurant Partner surface (``app/api/routes/partner.py``), which is
  store/branch scoped by the route that uses it and whose summary/detail
  models (``StoreSummaryResponse`` and friends) live at the end of the file.

Partner request models deliberately keep the administration-only fields
(``review_status``, ``verification_status``) out of reach at the route level,
not by hiding the shared models here.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


class BrandCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    logo_url: HttpUrl | None = None


class BrandReviewRequest(BaseModel):
    review_status: str = Field(pattern=r"^(draft|pending_review|approved|rejected)$")


class BrandUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    logo_url: HttpUrl | None = None

    @model_validator(mode="after")
    def require_change(self) -> BrandUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one brand field is required.")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Brand name cannot be null.")
        return self


class BrandResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    logo_url: str | None
    review_status: str
    is_active: bool
    created_at: datetime


class BranchCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    timezone_name: str = Field(min_length=1, max_length=64)
    address: str | None = Field(default=None, max_length=512)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def validate_location_pair(self) -> BranchCreateRequest:
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be provided together.")
        _validate_timezone(self.timezone_name)
        return self


class StoreBranchCreateRequest(BranchCreateRequest):
    """Create an additional branch under an existing store (store-scoped)."""

    model_config = ConfigDict(extra="forbid")

    brand_id: uuid.UUID


class BranchProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    address: str | None = Field(default=None, max_length=512)

    @model_validator(mode="after")
    def require_change(self) -> BranchProfileUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one branch profile field is required.")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Branch name cannot be null.")
        return self


class BranchLocationUpdateRequest(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class BranchSettingsUpdateRequest(BaseModel):
    timezone_name: str = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_timezone(self) -> BranchSettingsUpdateRequest:
        _validate_timezone(self.timezone_name)
        return self


class BranchReviewRequest(BaseModel):
    review_status: str = Field(pattern=r"^(draft|pending_review|approved|rejected)$")


class BranchResponse(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    brand_id: uuid.UUID
    name: str
    address: str | None
    timezone_name: str
    latitude: float | None
    longitude: float | None
    review_status: str
    # Derived public-visibility flag: supplied by the administration surface,
    # omitted (None) by the partner surface, which gates on membership instead.
    is_active: bool | None = None
    city: str | None
    district: str | None
    contact_label: str | None
    is_test_data: bool
    test_data_retired: bool
    data_verification_status: str
    location_source: str | None
    test_service_status: str
    delivery_radius_m: int | None
    delivery_fee: Decimal | None
    delivery_policy_source: str | None
    # Provenance: set when the row came from an ingested dataset, and when a
    # human last edited it (which makes later imports skip it).
    source_key: str | None = None
    manually_edited_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class OpeningHourCreateRequest(BaseModel):
    day_of_week: int = Field(ge=0, le=6)
    opens_at: time
    closes_at: time
    verification_status: str = Field(
        default="proposed", pattern=r"^(proposed|confirmed|rejected)$"
    )

    @model_validator(mode="after")
    def validate_interval(self) -> OpeningHourCreateRequest:
        if self.opens_at == self.closes_at:
            raise ValueError("Opening and closing times must differ.")
        return self


class OpeningHourUpdateRequest(BaseModel):
    opens_at: time | None = None
    closes_at: time | None = None
    is_active: bool | None = None
    verification_status: str | None = Field(
        default=None, pattern=r"^(proposed|confirmed|rejected)$"
    )

    @model_validator(mode="after")
    def require_change(self) -> OpeningHourUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one opening-hours field is required.")
        if any(
            getattr(self, field_name) is None for field_name in self.model_fields_set
        ):
            raise ValueError("Opening-hours values cannot be null.")
        return self


class OpeningHourResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    branch_id: uuid.UUID
    day_of_week: int
    opens_at: time
    closes_at: time
    is_active: bool
    source: str
    verification_status: str


class MenuCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=512)
    sort_order: int = Field(default=0, ge=0, le=10000)


class MenuUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=512)
    sort_order: int | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> MenuUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one menu field is required.")
        if any(
            getattr(self, field_name) is None
            for field_name in ("name", "sort_order", "is_active")
            if field_name in self.model_fields_set
        ):
            raise ValueError("Menu name, sort order and active state cannot be null.")
        return self


class MenuResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    branch_id: uuid.UUID
    name: str
    description: str | None
    sort_order: int
    is_active: bool


class CategoryCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=512)
    sort_order: int = Field(default=0, ge=0, le=10000)


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    menu_id: uuid.UUID
    name: str
    description: str | None
    sort_order: int
    is_active: bool


class CategoryUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=512)
    sort_order: int | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> CategoryUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one category field is required.")
        if any(
            getattr(self, field_name) is None
            for field_name in ("name", "sort_order", "is_active")
            if field_name in self.model_fields_set
        ):
            raise ValueError(
                "Category name, sort order and active state cannot be null."
            )
        return self


class ItemCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    image_url: HttpUrl | None = None
    sort_order: int = Field(default=0, ge=0, le=10000)


class ItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    category_id: uuid.UUID
    name: str
    description: str | None
    image_url: str | None
    sort_order: int
    is_active: bool
    # Provenance: set when the row came from an ingested dataset, and when a
    # human last edited it (which makes later imports skip it).
    source_key: str | None = None
    manually_edited_at: datetime | None = None


class ItemUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    image_url: HttpUrl | None = None
    sort_order: int | None = Field(default=None, ge=0, le=10000)
    is_active: bool | None = None

    @model_validator(mode="after")
    def require_change(self) -> ItemUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one item field is required.")
        if any(
            getattr(self, field_name) is None
            for field_name in ("name", "sort_order", "is_active")
            if field_name in self.model_fields_set
        ):
            raise ValueError("Item name, sort order and active state cannot be null.")
        return self


class BranchItemUpdateRequest(BaseModel):
    price: Decimal = Field(gt=0, max_digits=10, decimal_places=3)
    currency: str = Field(default="JOD", pattern=r"^[A-Z]{3}$")
    is_available: bool


class BranchItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    branch_id: uuid.UUID
    item_id: uuid.UUID
    price: Decimal
    currency: str
    is_available: bool


class PublicItemResponse(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    image_url: str | None
    price: Decimal
    currency: str
    is_available: bool
    is_test_data: bool


class PublicCategoryResponse(BaseModel):
    id: uuid.UUID
    name: str
    items: list[PublicItemResponse]


class PublicMenuResponse(BaseModel):
    id: uuid.UUID
    name: str
    categories: list[PublicCategoryResponse]


class CatalogItemResponse(ItemResponse):
    branch_item: BranchItemResponse | None


class CatalogCategoryResponse(CategoryResponse):
    items: list[CatalogItemResponse]


class MenuCatalogResponse(MenuResponse):
    categories: list[CatalogCategoryResponse]


class CatalogSearchResult(BaseModel):
    brand_id: uuid.UUID
    brand_name: str
    branch_id: uuid.UUID
    branch_name: str
    address: str | None
    branch_city: str | None
    branch_district: str | None
    timezone_name: str
    is_test_data: bool
    branch_service_status: str
    delivery_radius_m: int | None
    delivery_fee: Decimal | None
    delivery_fee_currency: str | None
    delivery_available: bool | None
    menu_id: uuid.UUID
    menu_name: str
    category_id: uuid.UUID
    category_name: str
    item_id: uuid.UUID
    item_name: str
    description: str | None
    image_url: str | None
    price: Decimal
    currency: str
    is_available: bool
    distance_m: float | None


class CatalogSearchResponse(BaseModel):
    query: str
    results: list[CatalogSearchResult]
    #: False when the public catalog has no published branches at all, so a
    #: caller can tell "nothing is published yet" apart from "no item matched".
    catalog_available: bool = True


def _validate_timezone(timezone_name: str) -> None:
    try:
        ZoneInfo(timezone_name)
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("A valid IANA timezone is required.") from exc


# ---------------------------------------------------------------------------
# Restaurant Partner surface: store / membership
# ---------------------------------------------------------------------------


class StoreSummaryResponse(BaseModel):
    id: uuid.UUID
    name: str
    is_active: bool
    role_key: str | None
    role_name: str | None
    branch_count: int
    permissions: list[str]


class BranchSummaryResponse(BaseModel):
    id: uuid.UUID
    name: str
    city: str | None
    district: str | None
    review_status: str
    address: str | None


class StoreDetailResponse(StoreSummaryResponse):
    created_at: datetime
    branches: list[BranchSummaryResponse]


class PermissionSetResponse(BaseModel):
    store_id: uuid.UUID
    role_key: str | None
    role_name: str | None
    permissions: list[str]


class StaffMemberResponse(BaseModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    phone_e164: str
    status: str
    role_key: str
    role_name: str
    created_at: datetime
