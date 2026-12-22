from __future__ import annotations

import sys as _sys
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


class StaffLoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class GoogleLoginRequest(BaseModel):
    """Web-only exchange of a verified Google ID token for SOFRA tokens."""

    id_token: str = Field(min_length=100, max_length=8192)
    nonce: str = Field(min_length=16, max_length=256)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(max_length=256)


class LogoutRequest(BaseModel):
    """Optional body for ``POST /auth/logout`` (M11-4).

    Supplying the refresh token lets a client revoke its session after the
    120-second access token has expired. Without it, logout keeps requiring a
    valid access token.
    """

    refresh_token: str | None = Field(default=None, min_length=32, max_length=256)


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


class MfaLoginRequest(BaseModel):
    challenge_token: str = Field(min_length=32, max_length=128)
    code: str = Field(pattern=r"^[0-9]{6}$")


class AdminMfaEnrollmentRequestBody(BaseModel):
    target_user_id: uuid.UUID
    replaces_existing: bool = False


class AdminMfaEnrollmentResponse(BaseModel):
    request_id: uuid.UUID
    provisioning_uri: str
    expires_at: datetime


class AdminMfaReplacementActivationRequest(BaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$")


class MfaChallengeResponse(BaseModel):
    requires_mfa: Literal[True] = True
    challenge_token: str
    expires_in: Literal[300] = 300
    requires_password_change: bool = False


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: Literal[120] = 120
    refresh_token: str
    session_id: uuid.UUID
    requires_password_change: bool = False


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class MeProfileUpdateRequest(BaseModel):
    """Customer-chosen display name (the onboarding step that precedes chat)."""

    full_name: str | None = Field(default=None, min_length=1, max_length=120)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    phone_e164: str | None
    status: str
    phone_verified_at: datetime | None
    full_name: str | None = None
    profile_completed: bool = True
    email: str | None = None
    email_verified_at: datetime | None = None
    global_role: str | None
    username: str | None = None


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


class StoreRoleAdminResponse(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    key: str
    name: str
    is_active: bool
    permission_keys: list[str] = Field(default_factory=list)


class StoreMembershipAdminResponse(BaseModel):
    id: uuid.UUID
    store_id: uuid.UUID
    user_id: uuid.UUID
    phone_e164: str
    store_role_id: uuid.UUID
    store_role_key: str
    store_role_name: str
    status: str
    created_at: datetime


class PermissionAssignmentRequest(BaseModel):
    permission_ids: list[uuid.UUID] = Field(max_length=100)


class GoogleNonceResponse(BaseModel):
    """Server-issued nonce returned to the BFF for Google ID Token binding."""

    nonce: str = Field(min_length=32, max_length=256)


class TestOtpRetrieveRequest(BaseModel):
    """Request to retrieve a test OTP (test deployment only)."""

    phone: str = Field(min_length=8, max_length=24)
    purpose: Literal["registration", "password_reset", "phone_change", "invitation_acceptance"] = "registration"


class TestOtpRetrieveResponse(BaseModel):
    """Response containing the test OTP code and expiry."""

    code: str = Field(pattern=r"^[0-9]{6}$")
    expires_at: datetime
    phone_e164: str
    purpose: str


# Resolve ForwardRefs for all Pydantic models in this module so OpenAPI
# generation works with Pydantic v2 and `uuid.UUID` field types.
_current_module = _sys.modules[__name__]
for _name in dir(_current_module):
    _obj = getattr(_current_module, _name)
    if isinstance(_obj, type) and issubclass(_obj, BaseModel) and _obj is not BaseModel:
        try:
            _obj.model_rebuild(force=True)
        except Exception:
            pass
