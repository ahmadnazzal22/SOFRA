from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

MemoryScope = Literal[
    "preferences",
    "dietary",
    "locale",
    "ordering",
    "accessibility",
]
MemorySource = Literal["user", "system", "assistant_confirmed"]


class MemoryConsentStatus(BaseModel):
    user_id: uuid.UUID
    enabled: bool
    allowed_scopes: list[str]
    consent_text_version: str | None = None
    granted_at: datetime | None = None
    revoked_at: datetime | None = None
    updated_at: datetime | None = None


class MemoryConsentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    allowed_scopes: list[MemoryScope] = Field(default_factory=list)
    consent_text_version: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def validate_scopes(self) -> MemoryConsentUpdateRequest:
        if self.enabled and not self.allowed_scopes:
            # Default to preferences when enabling without explicit scopes.
            self.allowed_scopes = ["preferences"]
        # Deduplicate while preserving order.
        deduped: list[MemoryScope] = []
        for scope in self.allowed_scopes:
            if scope not in deduped:
                deduped.append(scope)
        self.allowed_scopes = deduped
        return self


class MemoryRecordCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: MemoryScope = "preferences"
    key: str | None = Field(default=None, max_length=120)
    value_text: str = Field(min_length=1, max_length=500)
    source: MemorySource = "user"
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def normalize(self) -> MemoryRecordCreateRequest:
        self.value_text = self.value_text.strip()
        if self.key is not None:
            self.key = self.key.strip() or None
        if not self.value_text:
            raise ValueError("value_text cannot be empty.")
        # Prevent obvious sensitive payloads from being stored as "memory".
        lowered = self.value_text.lower()
        for forbidden in ("password", "otp", "token", "card", "cvv", "iban"):
            if forbidden in lowered:
                raise ValueError("Sensitive information cannot be stored in memory.")
        return self


class MemoryRecordUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: MemoryScope | None = None
    key: str | None = Field(default=None, max_length=120)
    value_text: str | None = Field(default=None, min_length=1, max_length=500)
    active: bool | None = None
    metadata: dict[str, Any] | None = None

    @model_validator(mode="after")
    def validate_any_change(self) -> MemoryRecordUpdateRequest:
        if not self.model_fields_set:
            raise ValueError("At least one field must be provided.")
        if self.value_text is not None:
            self.value_text = self.value_text.strip()
            if not self.value_text:
                raise ValueError("value_text cannot be empty.")
            lowered = self.value_text.lower()
            for forbidden in ("password", "otp", "token", "card", "cvv", "iban"):
                if forbidden in lowered:
                    raise ValueError(
                        "Sensitive information cannot be stored in memory."
                    )
        if self.key is not None:
            self.key = self.key.strip() or None
        return self


class MemoryRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    scope: str
    key: str | None
    value_text: str
    source: str
    active: bool
    metadata: dict[str, Any] = Field(
        default_factory=dict, validation_alias="metadata_json"
    )
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_record(cls, record: Any) -> "MemoryRecordResponse":
        return cls(
            id=record.id,
            scope=record.scope,
            key=record.key,
            value_text=record.value_text,
            source=record.source,
            active=record.active,
            metadata=getattr(record, "metadata_json", {}) or {},
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class MemoryListResponse(BaseModel):
    items: list[MemoryRecordResponse]
    total: int
