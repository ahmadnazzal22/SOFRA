from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.auth import StoreMembershipAdminResponse
from app.schemas.orders import OrderStatus


class AdminAccountItem(BaseModel):
    id: uuid.UUID
    phone_e164: str
    status: Literal["pending", "active", "suspended", "disabled"]
    phone_verified: bool
    created_at: datetime


class AdminAccountPage(BaseModel):
    items: list[AdminAccountItem]
    total: int
    offset: int
    limit: int


class AdminUserItem(BaseModel):
    """The exact account row shape consumed by the administration console."""

    id: uuid.UUID
    phone_e164: str
    status: str
    global_role: str | None
    phone_verified_at: datetime | None
    created_at: datetime
    username: str | None = None
    full_name: str | None = None
    email: str | None = None


class AdminUserPage(BaseModel):
    items: list[AdminUserItem]
    total: int
    offset: int
    limit: int


class AdminAuditLogItem(BaseModel):
    """Allowlisted audit projection; no raw credential-bearing details."""

    id: uuid.UUID
    event_type: str
    actor_user_id: uuid.UUID | None
    subject_user_id: uuid.UUID | None
    created_at: datetime
    details: dict[str, object]


class AdminAuditLogPage(BaseModel):
    items: list[AdminAuditLogItem]
    total: int
    offset: int
    limit: int


class AdminStoreMembershipItem(StoreMembershipAdminResponse):
    kind: Literal["store"] = "store"
    store_name: str | None = None


class AdminBrandMembershipItem(BaseModel):
    """Brand-scoped membership shown alongside store memberships."""

    kind: Literal["brand"] = "brand"
    id: uuid.UUID
    brand_id: uuid.UUID
    brand_name: str
    user_id: uuid.UUID
    role_key: str
    status: str
    created_at: datetime
    branch_ids: list[uuid.UUID] = Field(default_factory=list)


AdminMembershipItem = Annotated[
    AdminStoreMembershipItem | AdminBrandMembershipItem,
    Field(discriminator="kind"),
]


class AdminUserDetail(AdminUserItem):
    memberships: list[AdminMembershipItem]


class AdminOrderItem(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    branch_id: uuid.UUID
    customer_id: uuid.UUID
    status: OrderStatus
    total: Decimal
    currency: str
    created_at: datetime
    customer_phone: str
    branch_name: str
    store_name: str


class AdminOrderPage(BaseModel):
    items: list[AdminOrderItem]
    total: int
    offset: int
    limit: int

class StaffCreateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=12, max_length=256)
    phone: str = Field(min_length=8, max_length=24)
    email: str | None = Field(default=None, max_length=320)
    global_role_key: Literal["courier", "staff", "admin"] = "courier"
    status: Literal["active", "suspended", "disabled"] = "active"

class StaffUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    username: str | None = Field(default=None, min_length=3, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    phone: str | None = Field(default=None, min_length=8, max_length=24)
    email: str | None = Field(default=None, max_length=320)
    global_role_key: Literal["courier", "staff", "admin", "customer"] | None = None
    status: Literal["active", "suspended", "disabled", "pending"] | None = None

class PasswordResetRequest(BaseModel):
    password: str = Field(min_length=12, max_length=256)
