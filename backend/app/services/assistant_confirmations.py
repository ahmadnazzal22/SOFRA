"""Server-issued quote confirmation for assistant orders.

The model never creates an order.  It can only help the customer assemble a
cart; the backend quotes that cart, issues a short-lived token, and the app
confirms explicitly.  Confirmation re-runs the authoritative quote and the
existing order service, so an unavailable item or changed price cannot be
hidden behind a stale token.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.assistant import AssistantOrderConfirmation
from app.models.identity import User
from app.schemas.orders import (
    OrderCreateRequest,
    OrderQuoteResponse,
    OrderResponse,
)
from app.services.assistant_conversations import (
    AssistantConversationNotFound,
    get_conversation,
)
from app.services.orders import create_order, get_customer_order, quote_order

CONFIRMATION_TTL = timedelta(minutes=10)
_TOKEN_BYTES = 32
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class ConfirmationError(RuntimeError):
    status_code = 409
    detail = "The order confirmation is invalid."


class ConfirmationNotFound(ConfirmationError):
    status_code = 404
    detail = "Order confirmation not found."


class ConfirmationExpired(ConfirmationError):
    status_code = 409
    detail = "The quote has expired. Request a new quote before confirming."


class ConfirmationConsumed(ConfirmationError):
    status_code = 409
    detail = "This confirmation has already been used."


class ConfirmationMismatch(ConfirmationError):
    status_code = 409
    detail = "The confirmed cart does not match the quoted cart."


@dataclass(frozen=True)
class ConfirmationResult:
    token: str
    expires_at: datetime
    quote: OrderQuoteResponse
    conversation_id: uuid.UUID | None


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _canonical_request(payload: OrderCreateRequest) -> OrderCreateRequest:
    return OrderCreateRequest.model_validate(
        payload.model_dump(
            exclude={"confirmation_token", "conversation_id"}
        )
    )


def _request_hash(payload: OrderCreateRequest) -> str:
    serialized = _canonical_request(payload).model_dump(mode="json")
    items = serialized.get("items")
    if isinstance(items, list):
        serialized["items"] = sorted(
            items, key=lambda entry: str(entry.get("item_id", ""))
        )
    return hashlib.sha256(
        json.dumps(serialized, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _normalize_idempotency_key(key: str) -> str:
    normalized = key.strip()
    if not _IDEMPOTENCY_KEY.fullmatch(normalized):
        raise HTTPException(
            status_code=422,
            detail="Idempotency-Key is invalid.",
        )
    return normalized


def create_confirmation(
    session: Session,
    user: User,
    payload: OrderCreateRequest,
    *,
    conversation_id: uuid.UUID | None = None,
) -> ConfirmationResult:
    if conversation_id is not None:
        try:
            get_conversation(session, user, conversation_id)
        except AssistantConversationNotFound:
            raise HTTPException(
                status_code=404, detail="Conversation not found."
            ) from None

    canonical = _canonical_request(payload)
    quote = quote_order(session, user, canonical)
    token = secrets.token_urlsafe(_TOKEN_BYTES)
    expires_at = datetime.now(timezone.utc) + CONFIRMATION_TTL
    row = AssistantOrderConfirmation(
        user_id=user.id,
        conversation_id=conversation_id,
        token_hash=_token_hash(token),
        request_hash=_request_hash(canonical),
        total=quote.total,
        currency=quote.currency,
        expires_at=expires_at,
        created_at=datetime.now(timezone.utc),
    )
    session.add(row)
    session.flush()
    return ConfirmationResult(
        token=token,
        expires_at=expires_at,
        quote=quote,
        conversation_id=conversation_id,
    )


def confirm_order(
    session: Session,
    user: User,
    payload: OrderCreateRequest,
    *,
    token: str,
    idempotency_key: str,
) -> OrderResponse:
    key = _normalize_idempotency_key(idempotency_key)
    canonical = _canonical_request(payload)
    row = session.scalar(
        select(AssistantOrderConfirmation)
        .where(
            AssistantOrderConfirmation.token_hash == _token_hash(token),
            AssistantOrderConfirmation.user_id == user.id,
        )
        .with_for_update()
    )
    if row is None:
        raise ConfirmationNotFound()
    if row.consumed_at is not None:
        if row.idempotency_key == key and row.order_id is not None:
            return get_customer_order(session, user, row.order_id)
        raise ConfirmationConsumed()
    now = datetime.now(timezone.utc)
    if row.expires_at <= now:
        raise ConfirmationExpired()
    if row.request_hash != _request_hash(canonical):
        raise ConfirmationMismatch()
    if row.idempotency_key is not None and row.idempotency_key != key:
        raise ConfirmationConsumed()

    # create_order revalidates branch, items, availability and prices, then
    # compares its fresh total with the quoted total. A changed cart raises
    # 409 and the token remains unconsumed for a fresh quote.
    order = create_order(
        session,
        user,
        canonical,
        key,
        expected_total=row.total,
    )
    row.consumed_at = now
    row.order_id = order.id
    row.idempotency_key = key
    session.flush()
    return order
