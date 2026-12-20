"""Delivery-row transitions that must follow the order status machine.

``app.services.orders`` owns the authoritative order status. Whenever an order
reaches a state that ends the trip, the matching ``order_deliveries`` row has to
move with it in the same transaction; otherwise a cancelled order keeps an
"active" delivery, the courier keeps the order on their list and
``assign_courier`` can never reuse the row.

Kept in its own module so both the order service and the tracking service can
import it without a circular import (``delivery_tracking`` already imports
``orders``).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.courier import CourierOffer
from app.models.delivery import OrderDelivery


def cancel_delivery_for_order(
    session: Session, order_id: uuid.UUID
) -> OrderDelivery | None:
    """Close the delivery row and any live offer of a cancelled/rejected order.

    Idempotent: an already cancelled row is left untouched, so a retried
    decision cannot overwrite the original ``cancelled_at``. A delivered row is
    never downgraded — that would corrupt the record of a completed trip.
    """
    now = datetime.now(timezone.utc)
    offers = session.scalars(
        select(CourierOffer)
        .where(
            CourierOffer.order_id == order_id,
            CourierOffer.status == "pending",
        )
        .with_for_update()
    ).all()
    for offer in offers:
        offer.status = "cancelled"
        offer.cancelled_at = now
    delivery = session.scalar(
        select(OrderDelivery)
        .where(OrderDelivery.order_id == order_id)
        .with_for_update()
    )
    if delivery is None:
        # No courier was ever assigned: nothing to close.
        return None
    if delivery.state == "cancelled":
        return delivery
    if delivery.state == "delivered":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A completed delivery cannot be cancelled.",
        )
    delivery.state = "cancelled"
    delivery.cancelled_at = datetime.now(timezone.utc)
    return delivery


__all__ = ["cancel_delivery_for_order"]
