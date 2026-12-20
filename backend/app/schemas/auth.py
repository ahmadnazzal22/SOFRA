from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RegisterRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    password: str = Field(min_length=12, max_length=256)


class VerifyPhoneRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    code: str = Field(pattern=r"^[0-9]{6}$")


class ResendOtpRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    purpose: Literal["registration", "password_reset"] = "registration"


class LoginRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    password: str = Field(min_length=1, max_length=256)
class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=32, max_length=256)


class ForgotPasswordRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)


class ResetPasswordRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    code: str = Field(pattern=r"^[0-9]{6}$")
    new_password: str = Field(min_length=12, max_length=256)


class InvitationOtpRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    phone: str = Field(min_length=8, max_length=24)


class AcceptInvitationRequest(BaseModel):
    token: str = Field(min_length=32, max_length=256)
    phone: str = Field(min_length=8, max_length=24)
    code: str = Field(pattern=r"^[0-9]{6}$")
    password: str | None = Field(default=None, min_length=12, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: Literal[120] = 120
    refresh_token: str
    session_id: uuid.UUID


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    phone_e164: str
    status: str
    phone_verified_at: datetime | None
    global_role: str | None


class InvitationCreateRequest(BaseModel):
    phone: str = Field(min_length=8, max_length=24)
    global_role_key: Literal["courier", "admin"] | None = None
    store_id: uuid.UUID | None = None
    store_role_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def validate_target(self) -> InvitationCreateRequest:
        if self.store_id is None:
            if self.store_role_id is not None or self.global_role_key is None:
                raise ValueError("Select one global role or store role target.")
        elif self.store_role_id is None or self.global_role_key is not None:
            raise ValueError("Store invitations require a store role only.")
        return self


class InvitationResponse(BaseModel):
    id: uuid.UUID
    token: str
    phone_e164: str
    expires_at: datetime


class InvitationListItem(BaseModel):
    id: uuid.UUID
    phone_e164: str
    global_role_id: uuid.UUID | None
    store_id: uuid.UUID | None
    store_role_id: uuid.UUID | None
    created_at: datetime
    expires_at: datetime
    accepted_at: datetime | None
    cancelled_at: datetime | None


class UserStatusRequest(BaseModel):
    status: Literal["active", "suspended", "disabled"]


class MembershipCreateRequest(BaseModel):
    user_id: uuid.UUID
    store_role_id: uuid.UUID


class MembershipUpdateRequest(BaseModel):
    status: Literal["active", "suspended", "revoked"] | None = None
    store_role_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def require_change(self) -> MembershipUpdateRequest:
        if self.status is None and self.store_role_id is None:
            raise ValueError("At least one membership field must be provided.")
        return self


class MembershipResponse(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    user_id: uuid.UUID
    store_role_id: uuid.UUID
    status: str
    created_at: datetime


class PermissionAssignmentRequest(BaseModel):
    permission_ids: list[uuid.UUID] = Field(max_length=100)


class StaffLoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class MfaVerifyRequest(BaseModel):
    challenge_id: uuid.UUID
    token: str = Field(min_length=1, max_length=128)


class StaffLoginResponse(BaseModel):
    kind: Literal["tokens", "mfa_required"]
    access_token: str | None = None
    refresh_token: str | None = None
    expires_in: int | None = None
    session_id: uuid.UUID | None = None
    challenge_id: uuid.UUID | None = None
    challenge_token: str | None = None


class AdminUserCreateRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=12, max_length=256)
    role_key: Literal["courier", "staff", "admin"]
    store_id: uuid.UUID | None = None
    store_role_id: uuid.UUID | None = None
    full_name: str | None = Field(default=None, max_length=120)


class AdminUserResponse(BaseModel):
    id: uuid.UUID
    username: str | None
    role_key: str | None
    status: str


class ProvisionAdminRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=12, max_length=256)


class ProvisionAdminResponse(BaseModel):
    id: uuid.UUID
    username: str | None
    status: str


class AdminPasswordResetRequest(BaseModel):
    new_password: str = Field(min_length=12, max_length=256)


class AdminPasswordResetResponse(BaseModel):
    id: uuid.UUID
    username: str | None
    status: str
    sessions_revoked: int
