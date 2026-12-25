from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app.schemas.catalog import CatalogSearchResponse
from app.services import pydantic_ai_assistant_adapter as adapter_module
from app.services.assistant_errors import AssistantProviderError
from app.services.assistant_runtime import AssistantModelContext
from app.services.pydantic_ai_assistant_adapter import PydanticAIAssistantAdapter


def _has_tool_return(messages) -> bool:
    return any(
        type(part).__name__ == "ToolReturnPart"
        for message in messages
        for part in getattr(message, "parts", ())
    )


def _context() -> AssistantModelContext:
    return AssistantModelContext(
        session=object(),
        user=SimpleNamespace(id="customer-123"),
        trace_id="trace-123",
    )


def _messages() -> list[dict[str, str]]:
    return [
        {"role": "system", "content": "System policy."},
        {"role": "user", "content": "بدي شاورما دجاج"},
    ]


def test_typed_tool_call_uses_server_user_and_grounds_text(monkeypatch) -> None:
    executed = []

    def execute_tool(session, name, arguments, user):
        executed.append((session, name, arguments, user))
        return CatalogSearchResponse(query=arguments["query"], results=[])

    monkeypatch.setattr(adapter_module, "execute_tool", execute_tool)

    def model_fn(messages, info):
        assert any(tool.name == "search_catalog" for tool in info.function_tools)
        if not _has_tool_return(messages):
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="search_catalog",
                        args={"query": "شاورما دجاج"},
                        tool_call_id="call-1",
                    )
                ]
            )
        return ModelResponse(parts=[TextPart("وجدت شاورما دجاج.")])

    adapter = PydanticAIAssistantAdapter(FunctionModel(model_fn))
    turn = adapter.complete(_messages(), [], context=_context())

    assert turn.handled_tools is True
    assert turn.text == "وجدت شاورما دجاج."
    assert turn.tools_used == ["search_catalog"]
    assert executed[0][1] == "search_catalog"
    assert executed[0][2]["query"] == "شاورما دجاج"
    assert executed[0][3].id == "customer-123"


def test_invalid_tool_arguments_never_execute_and_fail_closed(monkeypatch) -> None:
    def reject_execution(*args, **kwargs):
        pytest.fail("invalid arguments must not reach execute_tool")

    monkeypatch.setattr(adapter_module, "execute_tool", reject_execution)

    def model_fn(messages, info):
        del messages, info
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name="search_catalog",
                    args={"query": 123, "unknown_field": True},
                    tool_call_id="bad-args",
                )
            ]
        )

    adapter = PydanticAIAssistantAdapter(FunctionModel(model_fn))
    with pytest.raises(AssistantProviderError):
        adapter.complete(_messages(), [], context=_context())


def test_model_cannot_call_create_order(monkeypatch) -> None:
    def reject_execution(*args, **kwargs):
        pytest.fail("write tools must never be reachable from the agent")

    monkeypatch.setattr(adapter_module, "execute_tool", reject_execution)

    def model_fn(messages, info):
        del messages, info
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name="create_order",
                    args={},
                    tool_call_id="write-attempt",
                )
            ]
        )

    adapter = PydanticAIAssistantAdapter(FunctionModel(model_fn))
    with pytest.raises(AssistantProviderError):
        adapter.complete(_messages(), [], context=_context())


def test_tool_call_budget_fails_closed(monkeypatch) -> None:
    executed = {"count": 0}

    def execute_tool(session, name, arguments, user):
        del session, name, user
        executed["count"] += 1
        return CatalogSearchResponse(query=arguments["query"], results=[])

    monkeypatch.setattr(adapter_module, "execute_tool", execute_tool)

    def model_fn(messages, info):
        del messages, info
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name="search_catalog",
                    args={"query": "شاورما"},
                    tool_call_id=f"loop-{executed['count']}",
                )
            ]
        )

    adapter = PydanticAIAssistantAdapter(FunctionModel(model_fn))
    with pytest.raises(AssistantProviderError):
        adapter.complete(_messages(), [], context=_context())

    assert executed["count"] <= adapter_module._MAX_TOOL_CALLS


def test_tool_failure_is_returned_to_the_model_as_a_safe_retry(monkeypatch) -> None:
    calls = {"count": 0}

    def fail_tool(*args, **kwargs):
        calls["count"] += 1
        raise HTTPException(status_code=409, detail="branch unavailable")

    monkeypatch.setattr(adapter_module, "execute_tool", fail_tool)

    def model_fn(messages, info):
        del info
        if not _has_tool_return(messages):
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="search_catalog",
                        args={"query": "شاورما"},
                        tool_call_id="call-fail",
                    )
                ]
            )
        return ModelResponse(
            parts=[TextPart("ما قدرت أتحقق من التوفر حالياً.")]
        )

    adapter = PydanticAIAssistantAdapter(FunctionModel(model_fn))
    turn = adapter.complete(_messages(), [], context=_context())

    assert calls["count"] == 1
    assert turn.text == "ما قدرت أتحقق من التوفر حالياً."
    assert turn.tools_used == []
