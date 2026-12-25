from __future__ import annotations

import logging
import re
from typing import Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_db,
    is_test_environment,
    require_test_environment,
)
from app.models.assistant import AssistantConversation, AssistantMessage
from app.models.identity import User
from app.schemas.assistant import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantConversationCreateRequest,
    AssistantConversationDetailResponse,
    AssistantConversationResponse,
    AssistantMessageResponse,
    AssistantOrderConfirmRequest,
    AssistantOrderQuoteRequest,
    AssistantOrderQuoteResponse,
)
from app.schemas.orders import OrderResponse
from app.services.assistant_confirmations import (
    ConfirmationError,
    confirm_order,
    create_confirmation,
)
from app.services.assistant_conversations import (
    AssistantConversationNotFound,
    append_assistant_message,
    append_user_message,
    create_conversation,
    delete_conversation,
    get_conversation,
    list_conversations,
    list_messages,
    load_history,
)
from app.services.assistant_errors import (
    AssistantProviderError,
    AssistantProviderRateLimited,
    AssistantProviderTimeout,
)
from app.services.assistant_rate_limit import (
    AssistantRateLimited,
    enforce_assistant_rate_limit,
)
from app.services.assistant_runtime import (
    AssistantModelAdapter,
    run_assistant_turn,
)
from app.services.assistant_tools import execute_tool, tool_catalog

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/assistant",
    tags=["assistant tools"],
    dependencies=[Depends(require_test_environment)],
)

# Capability probe. It deliberately does *not* carry the test-environment
# dependency: its whole job is to tell an authenticated client whether the
# test-gated surfaces are served here, so the client can pick the published
# catalog path up front instead of provoking a 503 it has to interpret.
capabilities_router = APIRouter(
    prefix="/assistant",
    tags=["assistant capabilities"],
)

_REQUEST_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


class AssistantCapabilities(BaseModel):
    tools: bool
    chat: bool


@capabilities_router.get("/capabilities", response_model=AssistantCapabilities)
def get_assistant_capabilities(
    request: Request,
    user: User = Depends(get_current_user),
) -> AssistantCapabilities:
    del user
    tools_enabled = is_test_environment()
    adapter = getattr(request.app.state, "assistant_model_adapter", None)
    chat_enabled = tools_enabled and callable(getattr(adapter, "complete", None))
    return AssistantCapabilities(tools=tools_enabled, chat=chat_enabled)


def get_assistant_model_adapter(request: Request) -> AssistantModelAdapter:
    adapter = getattr(request.app.state, "assistant_model_adapter", None)
    if adapter is None or not callable(getattr(adapter, "complete", None)):
        raise HTTPException(
            status_code=503,
            detail="No approved assistant model provider is configured.",
        )
    return adapter


class ToolExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_name: str = Field(min_length=1, max_length=64)
    arguments: dict[str, Any]


class ToolExecutionResponse(BaseModel):
    tool_name: str
    result: dict[str, Any] | list[Any]


def _request_id(value: str | None) -> str:
    if not isinstance(value, str) or not value.strip():
        return uuid4().hex
    candidate = value.strip()
    if not _REQUEST_ID.fullmatch(candidate):
        raise HTTPException(status_code=422, detail="X-Request-ID is invalid.")
    return candidate


def _message_response(message: AssistantMessage) -> AssistantMessageResponse:
    content = message.content if isinstance(message.content, dict) else {}
    text = content.get("text")
    blocks = content.get("blocks")
    return AssistantMessageResponse(
        id=message.id,
        role=message.role,
        text=text if isinstance(text, str) else "",
        blocks=blocks if isinstance(blocks, list) else None,
        tool_name=message.tool_name,
        tool_status=message.tool_status,
        trace_id=message.trace_id,
        created_at=message.created_at,
        redacted_at=message.redacted_at,
    )


def _conversation_response(
    conversation: AssistantConversation,
) -> AssistantConversationResponse:
    return AssistantConversationResponse(
        id=conversation.id,
        status=conversation.status,
        locale=conversation.locale,
        summary=conversation.summary,
        state=conversation.state or {},
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        last_message_at=conversation.last_message_at,
        retention_expires_at=conversation.retention_expires_at,
    )


@router.get("/tools")
def get_tool_catalog(
    user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    del user
    return tool_catalog()


@router.post(
    "/conversations",
    response_model=AssistantConversationResponse,
    status_code=201,
)
def post_conversation(
    body: AssistantConversationCreateRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> AssistantConversationResponse:
    return _conversation_response(
        create_conversation(session, user, locale=body.locale)
    )


@router.get("/conversations", response_model=list[AssistantConversationResponse])
def get_conversations(
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=50),
) -> list[AssistantConversationResponse]:
    return [
        _conversation_response(conversation)
        for conversation in list_conversations(
            session, user, offset=offset, limit=limit
        )
    ]


@router.get(
    "/conversations/{conversation_id}",
    response_model=AssistantConversationDetailResponse,
)
def get_conversation_detail(
    conversation_id: UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> AssistantConversationDetailResponse:
    try:
        conversation = get_conversation(session, user, conversation_id)
    except AssistantConversationNotFound:
        raise HTTPException(status_code=404, detail="Conversation not found.") from None
    base = _conversation_response(conversation)
    return AssistantConversationDetailResponse(
        **base.model_dump(),
        messages=[
            _message_response(message)
            for message in list_messages(session, conversation)
        ],
    )


@router.delete("/conversations/{conversation_id}", status_code=204)
def delete_assistant_conversation(
    conversation_id: UUID,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> Response:
    try:
        delete_conversation(session, user, conversation_id)
    except AssistantConversationNotFound:
        raise HTTPException(status_code=404, detail="Conversation not found.") from None
    return Response(status_code=204)


@router.post("/chat", response_model=AssistantChatResponse)
def post_assistant_chat(
    body: AssistantChatRequest,
    response: Response,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    adapter: AssistantModelAdapter = Depends(get_assistant_model_adapter),
    request_id: str | None = Header(default=None, alias="X-Request-ID"),
) -> AssistantChatResponse:
    trace_id = uuid4().hex
    resolved_request_id = _request_id(request_id)
    response.headers["X-Assistant-Trace-ID"] = trace_id
    response.headers["X-Request-ID"] = resolved_request_id

    try:
        enforce_assistant_rate_limit(session, user)
    except AssistantRateLimited as error:
        raise HTTPException(
            status_code=429,
            detail="Too many assistant messages. Please try again shortly.",
            headers={"Retry-After": str(error.retry_after_seconds)},
        ) from None

    conversation: AssistantConversation
    if body.conversation_id is None:
        conversation = create_conversation(session, user, locale=body.locale)
    else:
        try:
            conversation = get_conversation(
                session, user, body.conversation_id, for_update=True
            )
        except AssistantConversationNotFound:
            raise HTTPException(
                status_code=404, detail="Conversation not found."
            ) from None
        if conversation.status != "active":
            raise HTTPException(status_code=409, detail="Conversation is closed.")

    response.headers["X-Conversation-ID"] = str(conversation.id)
    history = load_history(session, conversation)
    append_user_message(session, conversation, body.message, trace_id=trace_id)
    try:
        result = run_assistant_turn(
            session,
            user,
            body.message,
            adapter,
            history=history,
            trace_id=trace_id,
        )
    except AssistantProviderTimeout:
        logger.warning(
            "assistant_request_timed_out",
            extra={
                "assistant_trace_id": trace_id,
                "assistant_request_id": resolved_request_id,
            },
        )
        raise HTTPException(
            status_code=504,
            detail="The assistant took too long to respond. Please try again.",
        ) from None
    except AssistantProviderRateLimited:
        logger.warning(
            "assistant_provider_rate_limited",
            extra={
                "assistant_trace_id": trace_id,
                "assistant_request_id": resolved_request_id,
            },
        )
        raise HTTPException(
            status_code=429,
            detail=(
                "The assistant provider's free quota is exhausted. "
                "Please try again later."
            ),
            headers={"Retry-After": "60"},
        ) from None
    except AssistantProviderError:
        logger.error(
            "assistant_provider_failed",
            extra={
                "assistant_trace_id": trace_id,
                "assistant_request_id": resolved_request_id,
            },
        )
        raise HTTPException(
            status_code=502,
            detail="The assistant provider could not complete the request.",
        ) from None
    except HTTPException as error:
        logger.warning(
            "assistant_request_rejected",
            extra={
                "assistant_trace_id": trace_id,
                "assistant_request_id": resolved_request_id,
                "assistant_status_code": error.status_code,
            },
        )
        raise
    except Exception as error:
        logger.error(
            "assistant_request_failed",
            extra={
                "assistant_trace_id": trace_id,
                "assistant_request_id": resolved_request_id,
                "assistant_error_type": type(error).__name__,
            },
        )
        raise HTTPException(
            status_code=502,
            detail="The assistant provider could not complete the request.",
        ) from None

    assistant_message = append_assistant_message(
        session,
        conversation,
        result.answer,
        trace_id=trace_id,
        blocks=result.blocks,
    )
    return AssistantChatResponse(
        answer=result.answer,
        tools_used=result.tools_used,
        blocks=result.blocks,
        conversation_id=conversation.id,
        message_id=assistant_message.id,
        trace_id=trace_id,
    )


@router.post("/tools/execute", response_model=ToolExecutionResponse)
def post_tool_execution(
    body: ToolExecutionRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> ToolExecutionResponse:
    result = execute_tool(session, body.tool_name, body.arguments, user)
    serialized = result.model_dump(mode="json")
    if not isinstance(serialized, (dict, list)):
        raise HTTPException(
            status_code=500, detail="The assistant tool returned an invalid result."
        )
    return ToolExecutionResponse(tool_name=body.tool_name, result=serialized)


@router.post("/orders/quote", response_model=AssistantOrderQuoteResponse)
def post_assistant_order_quote(
    body: AssistantOrderQuoteRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> AssistantOrderQuoteResponse:
    result = create_confirmation(
        session,
        user,
        body,
        conversation_id=body.conversation_id,
    )
    return AssistantOrderQuoteResponse(
        quote=result.quote,
        confirmation_token=result.token,
        expires_at=result.expires_at,
        conversation_id=result.conversation_id,
    )


@router.post("/orders/confirm", response_model=OrderResponse, status_code=201)
def post_assistant_order_confirm(
    body: AssistantOrderConfirmRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", max_length=128),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
) -> OrderResponse:
    try:
        return confirm_order(
            session,
            user,
            body,
            token=body.confirmation_token,
            idempotency_key=idempotency_key,
        )
    except ConfirmationError as error:
        raise HTTPException(
            status_code=error.status_code, detail=error.detail
        ) from None
