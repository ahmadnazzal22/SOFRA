"""Customer notification inbox endpoints.

Every handler is scoped to the authenticated user: the recipient is taken from
the access token, never from the request, and no handler accepts a user or
phone parameter. The contract matches the Flutter client, which calls
``GET /notifications``, ``POST /notifications/{id}/read`` and
``POST /notifications/read-all`` and reads ``items``/``unread``.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models.identity import User
from app.schemas.notifications import (
    MarkAllReadResponse,
    NotificationItem,
    NotificationPageResponse,
    UnreadCountResponse,
)
from app.services import customer_notifications as inbox

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=NotificationPageResponse)
def get_notifications(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10_000),
    unread_only: bool = Query(default=False),
) -> NotificationPageResponse:
    rows, total, unread = inbox.list_notifications(
        session,
        user.id,
        limit=limit,
        offset=offset,
        unread_only=unread_only,
    )
    return NotificationPageResponse(
        items=[NotificationItem.model_validate(row) for row in rows],
        unread=unread,
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/unread-count", response_model=UnreadCountResponse)
def get_unread_count(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> UnreadCountResponse:
    return UnreadCountResponse(unread=inbox.count_unread(session, user.id))


@router.post("/read-all", response_model=MarkAllReadResponse)
def post_mark_all_read(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> MarkAllReadResponse:
    marked = inbox.mark_all_read(session, user.id)
    return MarkAllReadResponse(
        unread=inbox.count_unread(session, user.id), marked=marked
    )


@router.post("/{notification_id}/read", response_model=NotificationItem)
def post_mark_read(
    notification_id: uuid.UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> NotificationItem:
    row = inbox.mark_read(session, user.id, notification_id)
    return NotificationItem.model_validate(row)
