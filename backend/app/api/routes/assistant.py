from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import (
    get_current_user,
    get_db,
    is_test_environment,
    require_test_environment,
)
from app.models.identity import User
from app.schemas.assistant import AssistantChatRequest, AssistantChatResponse
from app.services.assistant_graph import (
    is_langgraph_available,
    run_assistant_turn_with_graph,
)
from app.services.assistant_provider import load_assistant_provider_config
from app.services.assistant_runtime import (
    AssistantModelAdapter,
    run_assistant_turn,
)
from app.services.assistant_tools import execute_tool, tool_catalog
from app.services.assistant_voice import build_voice_capabilities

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


class AssistantCapabilities(BaseModel):
    tools: bool
    chat: bool
    streaming: bool = False
    voice: dict[str, Any] | None = None
    orchestration: dict[str, Any] | None = None


@capabilities_router.get("/capabilities", response_model=AssistantCapabilities)
def get_assistant_capabilities(
    request: Request,
    user: User = Depends(get_current_user),
) -> AssistantCapabilities:
    del user
    tools_enabled = is_test_environment()
    adapter = getattr(request.app.state, "assistant_model_adapter", None)
    chat_enabled = tools_enabled and callable(getattr(adapter, "complete", None))
    config = getattr(request.app.state, "assistant_provider_config", None)
    if config is None:
        config = load_assistant_provider_config()
    voice = build_voice_capabilities(
        getattr(config, "voice_orchestrator", "pipecat") or "pipecat"
    )
    langgraph_enabled_env = os.getenv(
        "SOFRA_ASSISTANT_USE_LANGGRAPH", ""
    ).strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    return AssistantCapabilities(
        tools=tools_enabled,
        chat=chat_enabled,
        streaming=chat_enabled,
        voice=voice,
        orchestration={
            "default": "deterministic_runtime",
            "langgraph_available": is_langgraph_available(),
            "langgraph_enabled_env": langgraph_enabled_env,
        },
    )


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


@router.get("/tools")
def get_tool_catalog(
    user: User = Depends(get_current_user),
) -> list[dict[str, Any]]:
    del user
    return tool_catalog()


def _run_chat_turn(
    body: AssistantChatRequest,
    user: User,
    session: Session,
    adapter: AssistantModelAdapter,
    trace_id: str,
) -> AssistantChatResponse:
    use_graph = os.getenv("SOFRA_ASSISTANT_USE_LANGGRAPH", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    if use_graph:
        return run_assistant_turn_with_graph(
            session,
            user,
            body.message,
            adapter,
            history=body.history,
            trace_id=trace_id,
        )
    return run_assistant_turn(
        session,
        user,
        body.message,
        adapter,
        history=body.history,
        trace_id=trace_id,
    )


@router.post("/chat", response_model=AssistantChatResponse)
def post_assistant_chat(
    body: AssistantChatRequest,
    response: Response,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    adapter: AssistantModelAdapter = Depends(get_assistant_model_adapter),
) -> AssistantChatResponse:
    trace_id = uuid4().hex
    response.headers["X-Assistant-Trace-ID"] = trace_id
    try:
        return _run_chat_turn(body, user, session, adapter, trace_id)
    except HTTPException as error:
        logger.warning(
            "assistant_request_rejected",
            extra={
                "assistant_trace_id": trace_id,
                "assistant_status_code": error.status_code,
            },
        )
        raise
    except Exception as error:
        logger.error(
            "assistant_request_failed",
            extra={
                "assistant_trace_id": trace_id,
                "assistant_error_type": type(error).__name__,
            },
        )
        raise HTTPException(
            status_code=502,
            detail="The assistant provider could not complete the request.",
        ) from None


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


@router.post("/chat/stream")
def post_assistant_chat_stream(
    body: AssistantChatRequest,
    request: Request,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_db),
    adapter: AssistantModelAdapter = Depends(get_assistant_model_adapter),
) -> StreamingResponse:
    trace_id = uuid4().hex

    def generate() -> Iterator[str]:
        try:
            yield _sse(
                {
                    "type": "meta",
                    "trace_id": trace_id,
                    "streaming": "simulated",
                }
            )
            result = _run_chat_turn(body, user, session, adapter, trace_id)
            answer = result.answer or ""
            # Chunk the final answer to provide a stream contract; provider-native
            # token streaming can replace this when available.
            chunk_size = 80
            for i in range(0, len(answer), chunk_size):
                yield _sse({"type": "delta", "text": answer[i : i + chunk_size]})
            yield _sse(
                {
                    "type": "done",
                    "response": result.model_dump(mode="json"),
                }
            )
        except HTTPException as error:
            yield _sse(
                {
                    "type": "error",
                    "trace_id": trace_id,
                    "status_code": error.status_code,
                    "detail": error.detail,
                }
            )
        except Exception:
            yield _sse(
                {
                    "type": "error",
                    "trace_id": trace_id,
                    "status_code": 502,
                    "detail": "The assistant provider could not complete the request.",
                }
            )

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Assistant-Trace-ID": trace_id,
        },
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
