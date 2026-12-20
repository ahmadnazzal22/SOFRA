"""Response models for the customer notification inbox.

The field names are pinned by the Flutter client
(``lib/features/notifications/models/notification_models.dart``):
``id``, ``kind``, ``title``, ``body``, ``entity_type``, ``entity_id``,
``read_at``, ``created_at`` — plus the page envelope ``items`` and ``unread``.
Anything else here is additive and ignored by that client.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, field_serializer


class NotificationItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    title: str
    body: str | None = None
    entity_type: str | None = None
    entity_id: uuid.UUID | None = None
    read_at: datetime | None = None
    created_at: datetime

    @field_serializer("read_at", "created_at")
    def _serialize_utc(self, value: datetime | None) -> datetime | None:
        """Emit one timezone form regardless of the server session timezone.

        A freshly written row carries the Python UTC value, while a row read
        back carries the database session offset; without this the same
        timestamp would switch between ``Z`` and ``+03:00`` across requests.
        """

        if value is None:
            return None
        return value.astimezone(timezone.utc)


class NotificationPageResponse(BaseModel):
    items: list[NotificationItem]
    # Unread count for the whole inbox, never just for the returned page.
    unread: int
    total: int
    limit: int
    offset: int


class UnreadCountResponse(BaseModel):
    unread: int


class MarkAllReadResponse(BaseModel):
    unread: int
    marked: int


__all__ = [
    "MarkAllReadResponse",
    "NotificationItem",
    "NotificationPageResponse",
    "UnreadCountResponse",
]
