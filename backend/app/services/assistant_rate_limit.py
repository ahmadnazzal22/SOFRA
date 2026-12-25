"""Per-user assistant request budget backed by PostgreSQL.

The counter is derived from persisted user messages, so it needs no Redis and
no extra table.  A transaction-scoped advisory lock serialises concurrent
requests for the same user; because the user message is appended after this
check, two simultaneous requests can both observe the last free slot, which is
an acceptable approximation for a conversational rate limit.
"""

from __future__ import annotations

import math
import os
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.assistant import AssistantConversation, AssistantMessage
from app.models.identity import User
from app.services.throttling import acquire_transaction_locks, database_now

DEFAULT_LIMIT_PER_MINUTE = 20
MAX_LIMIT_PER_MINUTE = 120
WINDOW = timedelta(minutes=1)


class AssistantRateLimited(RuntimeError):
    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__("Too many assistant messages. Please try again shortly.")
        self.retry_after_seconds = max(1, int(retry_after_seconds))


def _configured_limit() -> int:
    raw = os.getenv("SOFRA_ASSISTANT_RATE_LIMIT_PER_MINUTE", "").strip()
    if not raw:
        return DEFAULT_LIMIT_PER_MINUTE
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_LIMIT_PER_MINUTE
    return max(1, min(value, MAX_LIMIT_PER_MINUTE))


def enforce_assistant_rate_limit(
    session: Session,
    user: User,
    *,
    now: datetime | None = None,
) -> None:
    acquire_transaction_locks(session, [f"assistant:user:{user.id}"])
    instant = now if now is not None else database_now(session)
    count = session.scalar(
        select(func.count())
        .select_from(AssistantMessage)
        .join(
            AssistantConversation,
            AssistantConversation.id == AssistantMessage.conversation_id,
        )
        .where(
            AssistantConversation.user_id == user.id,
            AssistantMessage.role == "user",
            AssistantMessage.created_at >= instant - WINDOW,
            AssistantMessage.created_at <= instant,
        )
    )
    if int(count or 0) >= _configured_limit():
        raise AssistantRateLimited(math.ceil(WINDOW.total_seconds()))
