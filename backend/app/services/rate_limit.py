"""Shared rate limiting on PostgreSQL (no Redis in this deployment).

Each call takes a transaction-scoped advisory lock for the key, counts the
events inside the window, refuses with 429 + ``Retry-After`` when the limit is
reached, and otherwise appends one event row. The counter is therefore shared by
every worker and survives restarts.

Only a SHA-256 of ``scope:key`` is stored, so phone numbers never appear in the
table. Limits are module constants so the owner can tune them without touching
logic; they are deliberately generous (abuse ceilings, not business policy).
"""

from __future__ import annotations

import hashlib
import math
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.rate_limits import RateLimitEvent
from app.services.throttling import acquire_transaction_locks

# Per-customer order creation: a legitimate customer may order a few times an
# hour, retries are absorbed by the idempotency key (a replay returns the same
# order and is counted once), so 60/hour is far above real usage.
ORDER_CREATE_LIMIT = 60
ORDER_CREATE_WINDOW = timedelta(hours=1)

# Quotes are cheaper but heavier than a GET (PostGIS + promotions + loyalty);
# 240/hour allows generous comparison shopping.
QUOTE_LIMIT = 240
QUOTE_WINDOW = timedelta(hours=1)

# Reading a delivery is what the customer's map polls. A 5-second refresh is
# 12 requests a minute, so 120/minute leaves room for several open screens and
# retries while stopping a script from turning the endpoint into a free feed.
DELIVERY_READ_LIMIT = 120
DELIVERY_READ_WINDOW = timedelta(minutes=1)

# The courier's task list is polled far less often than the map.
COURIER_LIST_LIMIT = 60
COURIER_LIST_WINDOW = timedelta(minutes=1)

# Courier task acceptance is idempotent, so this only stops a stuck client loop.
COURIER_ACCEPT_LIMIT = 120
COURIER_ACCEPT_WINDOW = timedelta(hours=1)


def _hash_key(scope: str, key: str) -> str:
    return hashlib.sha256(f"{scope}:{key}".encode("utf-8")).hexdigest()


def enforce_rate_limit(
    session: Session,
    *,
    scope: str,
    key: str,
    limit: int,
    window: timedelta,
) -> None:
    if limit <= 0:
        return
    key_hash = _hash_key(scope, key)
    acquire_transaction_locks(session, [f"rate:{scope}:{key_hash}"])
    now = session.scalar(select(func.now()))
    window_start = now - window
    count, oldest = session.execute(
        select(
            func.count(RateLimitEvent.id),
            func.min(RateLimitEvent.occurred_at),
        ).where(
            RateLimitEvent.scope == scope,
            RateLimitEvent.key_hash == key_hash,
            RateLimitEvent.occurred_at >= window_start,
        )
    ).one()
    if int(count or 0) >= limit:
        retry_after = int(window.total_seconds())
        if oldest is not None:
            moment = oldest if oldest.tzinfo else oldest.replace(tzinfo=timezone.utc)
            elapsed = (moment + window - datetime.now(timezone.utc)).total_seconds()
            retry_after = max(1, math.ceil(elapsed))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Retry after the indicated delay.",
            headers={"Retry-After": str(retry_after)},
        )
    session.add(RateLimitEvent(scope=scope, key_hash=key_hash, occurred_at=now))
    session.flush()


def enforce_order_limits(session: Session, customer_id) -> None:
    enforce_rate_limit(
        session,
        scope="order.create",
        key=str(customer_id),
        limit=ORDER_CREATE_LIMIT,
        window=ORDER_CREATE_WINDOW,
    )


def enforce_quote_limits(session: Session, customer_id) -> None:
    enforce_rate_limit(
        session,
        scope="order.quote",
        key=str(customer_id),
        limit=QUOTE_LIMIT,
        window=QUOTE_WINDOW,
    )


def enforce_delivery_read_limits(session: Session, user_id) -> None:
    enforce_rate_limit(
        session,
        scope="delivery.read",
        key=str(user_id),
        limit=DELIVERY_READ_LIMIT,
        window=DELIVERY_READ_WINDOW,
    )


def enforce_courier_list_limits(session: Session, user_id) -> None:
    enforce_rate_limit(
        session,
        scope="courier.list",
        key=str(user_id),
        limit=COURIER_LIST_LIMIT,
        window=COURIER_LIST_WINDOW,
    )


def enforce_courier_accept_limits(session: Session, courier_id) -> None:
    enforce_rate_limit(
        session,
        scope="courier.accept",
        key=str(courier_id),
        limit=COURIER_ACCEPT_LIMIT,
        window=COURIER_ACCEPT_WINDOW,
    )


__all__ = [
    "COURIER_ACCEPT_LIMIT",
    "COURIER_LIST_LIMIT",
    "DELIVERY_READ_LIMIT",
    "ORDER_CREATE_LIMIT",
    "QUOTE_LIMIT",
    "enforce_courier_accept_limits",
    "enforce_courier_list_limits",
    "enforce_delivery_read_limits",
    "enforce_order_limits",
    "enforce_quote_limits",
    "enforce_rate_limit",
]
