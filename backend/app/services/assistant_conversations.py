"""User-scoped repository for assistant conversations.

Every query in this module is scoped by the authenticated ``User.id``.  A
conversation id is a lookup key, never an authorization claim: passing another
customer's id returns ``AssistantConversationNotFound`` rather than data or a
403 that would disclose the row's existence.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.assistant import AssistantConversation, AssistantMessage
from app.models.identity import User
from app.schemas.assistant import AssistantConversationMessage

DEFAULT_HISTORY_LIMIT = 20
DEFAULT_RETENTION_DAYS = 30
MAX_HISTORY_LIMIT = 50


class AssistantConversationNotFound(LookupError):
    """The conversation does not exist for this user."""


def create_conversation(
    session: Session,
    user: User,
    *,
    locale: str = "ar-JO",
    retention_days: int = DEFAULT_RETENTION_DAYS,
) -> AssistantConversation:
    now = datetime.now(timezone.utc)
    conversation = AssistantConversation(
        user_id=user.id,
        status="active",
        locale=locale,
        state={},
        created_at=now,
        updated_at=now,
        last_message_at=now,
        retention_expires_at=now + timedelta(days=retention_days),
    )
    session.add(conversation)
    session.flush()
    return conversation


def get_conversation(
    session: Session,
    user: User,
    conversation_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> AssistantConversation:
    query = select(AssistantConversation).where(
        AssistantConversation.id == conversation_id,
        AssistantConversation.user_id == user.id,
    )
    if for_update:
        query = query.with_for_update()
    conversation = session.scalar(query)
    if conversation is None:
        raise AssistantConversationNotFound(str(conversation_id))
    return conversation


def list_conversations(
    session: Session,
    user: User,
    *,
    offset: int = 0,
    limit: int = 20,
) -> list[AssistantConversation]:
    return list(
        session.scalars(
            select(AssistantConversation)
            .where(AssistantConversation.user_id == user.id)
            .order_by(
                AssistantConversation.last_message_at.desc(),
                AssistantConversation.id,
            )
            .offset(offset)
            .limit(limit)
        )
    )


def list_messages(
    session: Session,
    conversation: AssistantConversation,
    *,
    limit: int | None = None,
) -> list[AssistantMessage]:
    query = (
        select(AssistantMessage)
        .where(AssistantMessage.conversation_id == conversation.id)
        .order_by(AssistantMessage.sequence)
    )
    if limit is not None:
        query = query.limit(limit)
    return list(session.scalars(query))


def load_history(
    session: Session,
    conversation: AssistantConversation,
    *,
    limit: int = DEFAULT_HISTORY_LIMIT,
) -> list[AssistantConversationMessage]:
    """Return the most recent user/assistant text turns in chronological order.

    Tool rows are retained for audit and future structured rendering, but they
    are not replayed as free-form model instructions.  The model gets a bounded
    text transcript plus fresh tool results from the current turn.
    """

    bounded_limit = max(1, min(limit, MAX_HISTORY_LIMIT))
    rows = list(
        session.scalars(
            select(AssistantMessage)
            .where(
                AssistantMessage.conversation_id == conversation.id,
                AssistantMessage.role.in_(("user", "assistant")),
            )
            .order_by(AssistantMessage.sequence.desc())
            .limit(bounded_limit)
        )
    )
    rows.reverse()
    history: list[AssistantConversationMessage] = []
    for row in rows:
        text = row.content.get("text") if isinstance(row.content, dict) else None
        if not isinstance(text, str) or not text.strip():
            continue
        history.append(
            AssistantConversationMessage(role=row.role, content=text.strip())
        )
    return history


def append_message(
    session: Session,
    conversation: AssistantConversation,
    *,
    role: str,
    text: str,
    trace_id: str | None = None,
    tool_name: str | None = None,
    tool_call_id: str | None = None,
    tool_status: str | None = None,
    blocks: list[dict[str, Any]] | None = None,
) -> AssistantMessage:
    """Append one ordered message while holding the conversation row lock."""

    locked = session.scalar(
        select(AssistantConversation)
        .where(
            AssistantConversation.id == conversation.id,
            AssistantConversation.user_id == conversation.user_id,
        )
        .with_for_update()
    )
    if locked is None:
        raise AssistantConversationNotFound(str(conversation.id))

    next_sequence = int(
        session.scalar(
            select(
                func.coalesce(func.max(AssistantMessage.sequence), 0) + 1
            ).where(AssistantMessage.conversation_id == locked.id)
        )
        or 1
    )
    content: dict[str, Any] = {"text": text}
    if blocks:
        content["blocks"] = blocks
    message = AssistantMessage(
        conversation_id=locked.id,
        sequence=next_sequence,
        role=role,
        content=content,
        tool_name=tool_name,
        tool_call_id=tool_call_id,
        tool_status=tool_status,
        trace_id=trace_id,
    )
    session.add(message)
    now = datetime.now(timezone.utc)
    locked.last_message_at = now
    locked.updated_at = now
    session.flush()
    return message


def append_user_message(
    session: Session,
    conversation: AssistantConversation,
    text: str,
    *,
    trace_id: str | None = None,
) -> AssistantMessage:
    return append_message(
        session,
        conversation,
        role="user",
        text=text,
        trace_id=trace_id,
    )


def append_assistant_message(
    session: Session,
    conversation: AssistantConversation,
    text: str,
    *,
    trace_id: str | None = None,
    blocks: list[dict[str, Any]] | None = None,
) -> AssistantMessage:
    return append_message(
        session,
        conversation,
        role="assistant",
        text=text,
        trace_id=trace_id,
        blocks=blocks,
    )


def append_tool_message(
    session: Session,
    conversation: AssistantConversation,
    *,
    tool_name: str,
    tool_call_id: str | None,
    status: str,
    text: str,
    trace_id: str | None = None,
) -> AssistantMessage:
    return append_message(
        session,
        conversation,
        role="tool",
        text=text,
        trace_id=trace_id,
        tool_name=tool_name,
        tool_call_id=tool_call_id,
        tool_status=status,
    )


def set_summary(
    session: Session,
    conversation: AssistantConversation,
    summary: str,
) -> None:
    conversation.summary = summary.strip() or None
    conversation.updated_at = datetime.now(timezone.utc)
    session.flush()


def delete_conversation(
    session: Session,
    user: User,
    conversation_id: uuid.UUID,
) -> None:
    """Delete one conversation and its messages for its owner only.

    Another user's id raises ``AssistantConversationNotFound`` exactly like a
    missing id, so a caller cannot probe for the existence of foreign rows.
    """

    conversation = get_conversation(session, user, conversation_id)
    session.delete(conversation)
    session.flush()


def purge_expired_conversations(
    session: Session,
    *,
    now: datetime | None = None,
) -> int:
    """Delete conversations whose retention window has elapsed.

    Returns the number of deleted conversations.  This is the enforcement side
    of ``retention_expires_at``; it is intentionally not scheduled from the API
    process.  Operators run it from the maintenance command documented in the
    implementation report.
    """

    cutoff = now or datetime.now(timezone.utc)
    expired = list(
        session.scalars(
            select(AssistantConversation).where(
                AssistantConversation.retention_expires_at <= cutoff
            )
        )
    )
    for conversation in expired:
        session.delete(conversation)
    session.flush()
    return len(expired)
