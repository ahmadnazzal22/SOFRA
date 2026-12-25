from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException, Response
from sqlalchemy import select

from app.api.routes.assistant import post_assistant_chat
from app.models.assistant import AssistantConversation, AssistantMessage
from app.models.identity import User
from app.schemas.assistant import AssistantChatRequest
from app.services import assistant_conversations, assistant_rate_limit
from app.services.assistant_runtime import AssistantModelTurn


def _user(session, phone: str | None = None) -> User:
    user = User(
        phone_e164=phone or f"+9627{uuid.uuid4().int % 10**9:09d}",
        password_hash="not-a-real-hash",
        status="active",
        phone_verified_at=datetime.now(timezone.utc),
    )
    session.add(user)
    session.flush()
    return user


class _ReplyAdapter:
    def complete(self, messages, tools, *, context=None):
        del messages, tools, context
        return AssistantModelTurn(text="أهلاً، كيف بقدر أساعدك؟")


def test_conversation_is_owned_ordered_and_history_is_bounded(db_session) -> None:
    first = _user(db_session)
    second = _user(db_session)
    conversation = assistant_conversations.create_conversation(db_session, first)

    for index in range(25):
        role = "user" if index % 2 == 0 else "assistant"
        assistant_conversations.append_message(
            db_session,
            conversation,
            role=role,
            text=f"message-{index}",
        )

    rows = assistant_conversations.list_messages(db_session, conversation)
    assert [row.sequence for row in rows] == list(range(1, 26))
    assert [row.content["text"] for row in rows[:2]] == [
        "message-0",
        "message-1",
    ]
    history = assistant_conversations.load_history(db_session, conversation, limit=20)
    assert len(history) == 20
    assert history[0].content == "message-5"
    assert history[-1].content == "message-24"

    with pytest.raises(assistant_conversations.AssistantConversationNotFound):
        assistant_conversations.get_conversation(db_session, second, conversation.id)
    with pytest.raises(assistant_conversations.AssistantConversationNotFound):
        assistant_conversations.append_message(
            db_session,
            AssistantConversation(
                id=conversation.id,
                user_id=second.id,
            ),
            role="user",
            text="cross-user write",
        )


def test_chat_route_persists_both_sides_and_returns_server_ids(db_session) -> None:
    user = _user(db_session)
    response = Response()
    result = post_assistant_chat(
        AssistantChatRequest(message="بدي شاورما"),
        response,
        user,
        db_session,
        _ReplyAdapter(),
    )

    assert result.answer == "أهلاً، كيف بقدر أساعدك؟"
    assert result.conversation_id is not None
    assert result.message_id is not None
    assert response.headers["X-Conversation-ID"] == str(result.conversation_id)
    assert response.headers["X-Assistant-Trace-ID"] == result.trace_id

    conversation = db_session.scalar(
        select(AssistantConversation).where(
            AssistantConversation.id == result.conversation_id
        )
    )
    assert conversation is not None
    messages = assistant_conversations.list_messages(db_session, conversation)
    assert [(row.role, row.content["text"]) for row in messages] == [
        ("user", "بدي شاورما"),
        ("assistant", "أهلاً، كيف بقدر أساعدك؟"),
    ]


def test_chat_route_cannot_read_or_write_another_users_conversation(db_session) -> None:
    owner = _user(db_session)
    intruder = _user(db_session)
    conversation = assistant_conversations.create_conversation(db_session, owner)

    with pytest.raises(HTTPException) as error:
        post_assistant_chat(
            AssistantChatRequest(
                message="اقرأ محادثة غيري",
                conversation_id=conversation.id,
            ),
            Response(),
            intruder,
            db_session,
            _ReplyAdapter(),
        )

    assert error.value.status_code == 404
    assert list(
        db_session.scalars(
            select(AssistantMessage).where(
                AssistantMessage.conversation_id == conversation.id
            )
        )
    ) == []


def test_delete_conversation_is_owner_scoped(db_session) -> None:
    owner = _user(db_session)
    intruder = _user(db_session)
    conversation = assistant_conversations.create_conversation(db_session, owner)
    assistant_conversations.append_user_message(db_session, conversation, "hi")

    with pytest.raises(assistant_conversations.AssistantConversationNotFound):
        assistant_conversations.delete_conversation(
            db_session, intruder, conversation.id
        )
    assert assistant_conversations.list_messages(db_session, conversation)

    assistant_conversations.delete_conversation(db_session, owner, conversation.id)
    assert (
        db_session.scalar(
            select(AssistantConversation).where(
                AssistantConversation.id == conversation.id
            )
        )
        is None
    )
    assert (
        db_session.scalars(
            select(AssistantMessage).where(
                AssistantMessage.conversation_id == conversation.id
            )
        ).all()
        == []
    )


def test_purge_expired_conversations_deletes_only_expired(db_session) -> None:
    user = _user(db_session)
    expired = assistant_conversations.create_conversation(
        db_session, user, retention_days=1
    )
    kept = assistant_conversations.create_conversation(db_session, user)
    expired.retention_expires_at = datetime(2020, 1, 1, tzinfo=timezone.utc)
    db_session.flush()

    deleted = assistant_conversations.purge_expired_conversations(db_session)

    assert deleted == 1
    remaining = db_session.scalars(select(AssistantConversation.id)).all()
    assert remaining == [kept.id]


def test_rate_limit_is_enforced_from_persisted_user_messages(
    db_session, monkeypatch
) -> None:
    user = _user(db_session)
    conversation = assistant_conversations.create_conversation(db_session, user)
    monkeypatch.setenv("SOFRA_ASSISTANT_RATE_LIMIT_PER_MINUTE", "2")
    assistant_conversations.append_user_message(db_session, conversation, "one")
    assistant_conversations.append_user_message(db_session, conversation, "two")

    with pytest.raises(assistant_rate_limit.AssistantRateLimited) as error:
        assistant_rate_limit.enforce_assistant_rate_limit(db_session, user)

    assert error.value.retry_after_seconds == 60
