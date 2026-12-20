"""Customer in-app notification inbox.

Four rules shape this module:

* **The business transaction owns the row.** A notification is inserted with the
  caller's ``Session`` and flushed, exactly like the transactional outbox, so a
  rolled-back order change leaves no notification behind. A crash before commit
  loses both; the client retries the same request, which re-enters the same
  producer with the same ``dedupe_key`` and writes the row once.
* **Idempotent by dedupe key.** ``(user_id, dedupe_key)`` is unique and the
  insert is ``ON CONFLICT DO NOTHING``, so the same event reported twice (two
  status paths, a retried request, a replayed event) yields one row.
* **Owner-scoped reads.** Every query filters on the authenticated user's id.
  There is no code path that accepts a recipient from a request body, and a
  foreign notification id resolves to 404, not 403, so ids cannot be probed.
* **No sensitive payload.** Notifications carry a short order reference and a
  human sentence; they never repeat the phone number, address, totals or
  payment data.

The producer is the server-side order/delivery lifecycle. The inbox is *not*
derived from the WhatsApp/SMS outbox: channels may be disabled while the inbox
keeps working, and an inbox row never triggers an external send.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.notifications import CustomerNotification

# Events the order/delivery lifecycle can report. Keys are the ``event_type``
# values already used by the WhatsApp producer, so both producers agree on them.
_ORDER_CREATED = "order_created"
_ORDER_ACCEPTED = "order_accepted"
_ORDER_REJECTED = "order_rejected"
_ORDER_CANCELLED = "order_cancelled"
_ORDER_STATUS = "order_status_update"
_DELIVERY_UPDATE = "delivery_update"

_STATUS_CONTENT: dict[str, tuple[str, str, str]] = {
    "preparing": (
        "order.preparing",
        "طلبك قيد التجهيز",
        "المتجر يجهّز طلبك رقم {ref} الآن.",
    ),
    "ready": (
        "order.ready",
        "طلبك جاهز",
        "طلبك رقم {ref} جاهز وفي انتظار المندوب.",
    ),
    "out_for_delivery": (
        "order.out_for_delivery",
        "طلبك في الطريق",
        "المندوب في طريقه إليك بالطلب رقم {ref}.",
    ),
    "delivered": (
        "order.delivered",
        "تم تسليم طلبك",
        "تم تسليم الطلب رقم {ref}. شهية طيبة!",
    ),
}

_EVENT_CONTENT: dict[str, tuple[str, str, str]] = {
    _ORDER_CREATED: (
        "order.created",
        "تم استلام طلبك",
        "وصل طلبك رقم {ref} إلى المتجر وسيتم تأكيده قريباً.",
    ),
    _ORDER_ACCEPTED: (
        "order.accepted",
        "تم قبول طلبك",
        "قبل المتجر طلبك رقم {ref} وبدأ تجهيزه.",
    ),
    _ORDER_REJECTED: (
        "order.rejected",
        "لم يتم قبول طلبك",
        "تعذّر على المتجر قبول الطلب رقم {ref}.",
    ),
    _ORDER_CANCELLED: (
        "order.cancelled",
        "تم إلغاء طلبك",
        "تم إلغاء الطلب رقم {ref}.",
    ),
    _DELIVERY_UPDATE: (
        "delivery.status",
        "تحديث على التوصيل",
        "هناك تحديث على توصيل الطلب رقم {ref}.",
    ),
}

_FALLBACK_CONTENT = (
    "order.status",
    "تحديث على طلبك",
    "تغيّرت حالة الطلب رقم {ref}.",
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _order_reference(order_id: uuid.UUID) -> str:
    """Short, non-reversible reference safe to show in notification text."""

    return f"#{str(order_id)[:8].upper()}"


def _content_for(
    event_type: str, status_value: str | None, order_id: uuid.UUID
) -> tuple[str, str, str]:
    reference = _order_reference(order_id)
    if event_type == _ORDER_STATUS:
        kind, title, body = _STATUS_CONTENT.get(
            status_value or "", _FALLBACK_CONTENT
        )
    else:
        kind, title, body = _EVENT_CONTENT.get(event_type, _FALLBACK_CONTENT)
    return kind, title, body.format(ref=reference)


def record_notification(
    session: Session,
    *,
    user_id: uuid.UUID,
    kind: str,
    title: str,
    body: str | None = None,
    entity_type: str | None = None,
    entity_id: uuid.UUID | None = None,
    dedupe_key: str,
    created_at: datetime | None = None,
) -> CustomerNotification:
    """Insert one inbox row in the caller's transaction (idempotent).

    The row is flushed, not committed: the caller's transaction owns it. A
    failure here aborts that transaction, so a notification can never describe a
    change that was not committed — and the caller's retry re-enters this
    function with the same dedupe key instead of duplicating the row.
    """

    key = dedupe_key.strip()
    if not key:
        raise ValueError("A notification dedupe key is required.")
    if (entity_type is None) != (entity_id is None):
        raise ValueError("entity_type and entity_id must be set together.")

    values: dict[str, object] = {
        "id": uuid.uuid4(),
        "user_id": user_id,
        "kind": kind,
        "title": title,
        "body": body,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "dedupe_key": key,
    }
    if created_at is not None:
        values["created_at"] = created_at
    inserted = session.scalar(
        pg_insert(CustomerNotification)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["user_id", "dedupe_key"])
        .returning(CustomerNotification.id)
    )
    if inserted is None:
        existing = session.scalar(
            select(CustomerNotification).where(
                CustomerNotification.user_id == user_id,
                CustomerNotification.dedupe_key == key,
            )
        )
        if existing is None:  # pragma: no cover - only on an inconsistent read
            raise RuntimeError("The notification row disappeared.")
        return existing
    row = session.get(CustomerNotification, inserted)
    if row is None:  # pragma: no cover - the insert just returned this id
        raise RuntimeError("The notification row could not be loaded.")
    return row


def record_order_notification(
    session: Session,
    *,
    order: object,
    event_type: str,
    dedupe_key: str,
    status_value: str | None = None,
) -> CustomerNotification:
    """Produce the customer notification for an order/delivery event.

    ``order`` only needs ``id`` and ``customer_id``; the caller is always a
    server-side lifecycle service, never a request payload.
    """

    order_id = uuid.UUID(str(getattr(order, "id")))
    customer_id = uuid.UUID(str(getattr(order, "customer_id")))
    kind, title, body = _content_for(event_type, status_value, order_id)
    return record_notification(
        session,
        user_id=customer_id,
        kind=kind,
        title=title,
        body=body,
        entity_type="order",
        entity_id=order_id,
        dedupe_key=dedupe_key,
    )


def count_unread(session: Session, user_id: uuid.UUID) -> int:
    return int(
        session.scalar(
            select(func.count())
            .select_from(CustomerNotification)
            .where(
                CustomerNotification.user_id == user_id,
                CustomerNotification.read_at.is_(None),
            )
        )
        or 0
    )


def list_notifications(
    session: Session,
    user_id: uuid.UUID,
    *,
    limit: int = 20,
    offset: int = 0,
    unread_only: bool = False,
) -> tuple[list[CustomerNotification], int, int]:
    """Return ``(rows, total_for_filter, unread_for_inbox)``, newest first.

    ``created_at`` is the primary sort key and ``id`` breaks ties, so two rows
    written in the same transaction still paginate deterministically.
    """

    conditions = [CustomerNotification.user_id == user_id]
    if unread_only:
        conditions.append(CustomerNotification.read_at.is_(None))
    total = int(
        session.scalar(
            select(func.count())
            .select_from(CustomerNotification)
            .where(*conditions)
        )
        or 0
    )
    rows = list(
        session.scalars(
            select(CustomerNotification)
            .where(*conditions)
            .order_by(
                CustomerNotification.created_at.desc(),
                CustomerNotification.id.desc(),
            )
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return rows, total, count_unread(session, user_id)


def mark_read(
    session: Session, user_id: uuid.UUID, notification_id: uuid.UUID
) -> CustomerNotification:
    """Mark one owned notification read; a foreign id is indistinguishable."""

    row = session.scalar(
        select(CustomerNotification).where(
            CustomerNotification.id == notification_id,
            CustomerNotification.user_id == user_id,
        )
    )
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    if row.read_at is None:
        row.read_at = _utcnow()
        session.flush()
    return row


def mark_all_read(session: Session, user_id: uuid.UUID) -> int:
    """Mark every unread notification of this user; returns rows changed."""

    result = session.execute(
        update(CustomerNotification)
        .where(
            CustomerNotification.user_id == user_id,
            CustomerNotification.read_at.is_(None),
        )
        .values(read_at=_utcnow())
        .execution_options(synchronize_session=False)
    )
    session.flush()
    return int(result.rowcount or 0)


__all__ = [
    "count_unread",
    "list_notifications",
    "mark_all_read",
    "mark_read",
    "record_notification",
    "record_order_notification",
]
