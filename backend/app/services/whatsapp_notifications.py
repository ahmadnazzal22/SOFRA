"""Order event → notification intent.

The intent is written to the PostgreSQL outbox inside the caller's transaction,
so the notification is as durable as the order change itself (see
``app.services.notification_outbox``). No channel operation happens here.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models.notifications import NotificationOutbox
from app.services.notification_outbox import enqueue_notification

_TEMPLATES = {
    "order_created": "order_created",
    "order_confirmed": "order_confirmed",
    "order_accepted": "order_accepted",
    "order_rejected": "order_rejected",
    "order_cancelled": "order_cancelled",
    "order_status_update": "order_status_update",
    "delivery_update": "delivery_update",
}


def _template_for_event(event_type: str) -> str | None:
    return _TEMPLATES.get(event_type)


def schedule_order_event(
    session: Session,
    event_type: str,
    *,
    order_id: str,
    recipient_phone: str,
    variables: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    correlation_id: str | None = None,
) -> NotificationOutbox | None:
    """Record the customer notification for this order change.

    ``correlation_id`` is stored in the payload for tracing; the phone number is
    stored only as the delivery destination, never in the payload or logs.
    """

    template_name = _template_for_event(event_type)
    if template_name is None:
        payload: dict[str, Any] = {
            "body": f"SOFRA order {order_id}: {event_type}",
        }
    else:
        payload = {
            "template_name": template_name,
            "language": "ar",
            "variables": variables or {},
        }
    if correlation_id:
        payload["correlation_id"] = correlation_id

    return enqueue_notification(
        session,
        channel="whatsapp",
        event_type=event_type,
        destination=recipient_phone,
        dedupe_key=(idempotency_key or f"{event_type}:{order_id}").strip()[:200],
        payload=payload,
        order_id=uuid.UUID(str(order_id)),
    )


__all__ = ["schedule_order_event"]
