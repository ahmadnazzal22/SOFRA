from __future__ import annotations

import logging
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response
from pydantic import ValidationError

from app.api.routes import assistant as assistant_routes
from app.api.routes.assistant import get_assistant_model_adapter, post_assistant_chat
from app.schemas.assistant import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantConversationMessage,
)
from app.schemas.catalog import CatalogSearchResponse
from app.services import assistant_runtime
from app.services.assistant_runtime import (
    AssistantModelToolCall,
    AssistantModelTurn,
    _extract_budget_max,
    _query_terms,
    run_assistant_turn,
)


class ScriptedAdapter:
    def __init__(self, turns: list[AssistantModelTurn]) -> None:
        self.turns = iter(turns)
        self.requests: list[tuple[list[dict], list[dict]]] = []

    def complete(
        self,
        messages: list[dict],
        tools: list[dict],
        *,
        context=None,
    ) -> AssistantModelTurn:
        del context
        self.requests.append((messages, tools))
        return next(self.turns)


def _user():
    return SimpleNamespace(id="customer-id")


def test_assistant_runtime_executes_registered_tool_and_returns_model_answer(
    monkeypatch, caplog
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.assistant_runtime")
    sensitive_marker = "private-tool-argument-marker"
    result = CatalogSearchResponse(query=sensitive_marker, results=[])
    executed = []

    def execute(session, name, arguments, user):
        executed.append((session, name, arguments, user))
        return result

    monkeypatch.setattr(assistant_runtime, "execute_tool", execute)
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="call-1",
                        name="search_catalog",
                        arguments={"query": sensitive_marker},
                    )
                ]
            ),
            AssistantModelTurn(text="لم أجد أصنافاً مطابقة."),
        ]
    )
    user = _user()
    session = object()

    response = run_assistant_turn(
        session,
        user,
        f"ابحث عن {sensitive_marker}",
        adapter,
        trace_id="safe-trace-id",
    )

    assert response == AssistantChatResponse(
        answer="لم أجد أصنافاً مطابقة.",
        tools_used=["search_catalog"],
        blocks=[
            {
                "type": "catalog_results",
                "tool": "search_catalog",
                "results": [],
            }
        ],
    )
    assert executed == [
        (session, "search_catalog", {"query": sensitive_marker}, user)
    ]
    assert any(
        getattr(record, "assistant_trace_id", None) == "safe-trace-id"
        for record in caplog.records
    )
    assert sensitive_marker not in caplog.text
    assert "create_order" not in {
        tool["name"] for tool in adapter.requests[0][1]
    }
    assert adapter.requests[1][0][-1]["role"] == "tool"


def test_assistant_runtime_rejects_order_creation_by_model() -> None:
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="call-order",
                        name="create_order",
                        arguments={},
                    )
                ]
            )
        ]
    )

    with pytest.raises(HTTPException) as error:
        run_assistant_turn(object(), _user(), "اطلب الآن", adapter)

    assert error.value.status_code == 502


def test_invalid_tool_arguments_are_returned_to_model_without_execution(
    monkeypatch, caplog
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.assistant_runtime")
    sensitive_marker = "private-invalid-tool-argument"
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="invalid-search",
                        name="search_catalog",
                        arguments={"query": None, "notes": sensitive_marker},
                    )
                ]
            ),
            AssistantModelTurn(text="Which food would you like?"),
        ]
    )

    def reject_execution(*args, **kwargs):
        pytest.fail("Invalid tool arguments must not reach a tool handler.")

    monkeypatch.setattr(assistant_runtime, "execute_tool", reject_execution)

    response = run_assistant_turn(object(), _user(), "بدي أطلب اشي", adapter)

    assert response.answer == "أي صنف أو نوع أكل تقصد؟"
    assert response.tools_used == []
    feedback = adapter.requests[1][0][-1]
    assert feedback["role"] == "tool"
    assert feedback["tool_call_id"] == "invalid-search"
    assert "clarification_required" in feedback["content"]
    assert "Which food would you like?" not in response.answer
    assert sensitive_marker not in caplog.text
    assert sensitive_marker not in feedback["content"]


def test_invalid_search_is_recovered_from_explicit_current_user_text(
    monkeypatch,
) -> None:
    executed = []
    result = CatalogSearchResponse(query="شاورما دجاج", results=[])

    def execute(session, name, arguments, user):
        executed.append((name, arguments))
        return result

    monkeypatch.setattr(assistant_runtime, "execute_tool", execute)
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="missing-query",
                        name="search_catalog",
                        arguments={"query": None},
                    )
                ]
            ),
            AssistantModelTurn(text="لم أجد صنفاً مطابقاً."),
        ]
    )

    response = run_assistant_turn(
        object(),
        _user(),
        "بدي شاورما دجاج",
        adapter,
    )

    assert response.answer == "لم أجد صنفاً مطابقاً."
    assert len(executed) == 1
    assert executed[0][0] == "search_catalog"
    assert executed[0][1]["query"] == "شاورما دجاج"
    assert executed[0][1]["browse"] is False


def test_referential_search_reuses_explicit_prior_user_query(monkeypatch) -> None:
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="generic-followup",
                        name="search_catalog",
                        arguments={"query": "واحد"},
                    )
                ]
            ),
            AssistantModelTurn(text="وجدت الخيارات المتاحة."),
        ]
    )
    executed = []
    result = CatalogSearchResponse(query="شاورما دجاج", results=[])

    def execute(session, name, arguments, user):
        executed.append(arguments["query"])
        return result

    monkeypatch.setattr(assistant_runtime, "execute_tool", execute)
    response = run_assistant_turn(
        object(),
        _user(),
        "جيبلي واحد",
        adapter,
        history=[
            AssistantConversationMessage(role="user", content="بدي شاورما دجاج"),
            AssistantConversationMessage(
                role="assistant", content="بحثت في الكتالوج."
            ),
        ],
    )

    assert executed == ["شاورما دجاج"]
    assert response.tools_used == ["search_catalog"]


def test_repeated_invalid_search_returns_safe_clarification_not_gateway_error() -> None:
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id=f"invalid-{index}",
                        name="search_catalog",
                        arguments={"query": "واحد"},
                    )
                ]
            )
            for index in range(4)
        ]
    )

    response = run_assistant_turn(object(), _user(), "جيبلي واحد", adapter)

    assert response.answer == "أي صنف أو نوع أكل تقصد؟"
    assert response.tools_used == []
    assert len(adapter.requests) == 4


def test_query_terms_remove_hamza_spelled_vague_order_words() -> None:
    assert _query_terms("بدي أطلب اشي") == []


def test_model_browse_is_rejected_for_ambiguous_followup_without_context(
    monkeypatch,
) -> None:
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="ambiguous-browse",
                        name="search_catalog",
                        arguments={"query": None, "browse": True},
                    )
                ]
            ),
            AssistantModelTurn(text="أي صنف تقصد؟"),
        ]
    )

    def reject_execution(*args, **kwargs):
        pytest.fail("Ambiguous browse requests must not reach the catalog.")

    monkeypatch.setattr(assistant_runtime, "execute_tool", reject_execution)

    response = run_assistant_turn(object(), _user(), "جيبلي واحد", adapter)

    assert response.answer == "أي صنف أو نوع أكل تقصد؟"
    assert response.tools_used == []


def test_numeric_budget_is_enforced_by_server_before_catalog_search(
    monkeypatch,
) -> None:
    executed = []
    result = CatalogSearchResponse(query="برغر", results=[])

    def execute(session, name, arguments, user):
        executed.append((name, arguments))
        return result

    monkeypatch.setattr(assistant_runtime, "execute_tool", execute)
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="budget-search",
                        name="search_catalog",
                        arguments={
                            "query": "برغر",
                            "max_price": "15",
                            "price_currency": "USD",
                        },
                    )
                ]
            ),
            AssistantModelTurn(text="ما لقيت نتيجة ضمن ميزانيتك."),
        ]
    )

    run_assistant_turn(
        object(),
        _user(),
        "بدي برغر تحت 5 دنانير",
        adapter,
    )

    assert _extract_budget_max("بدي برغر تحت 5 دنانير") == (
        assistant_runtime.Decimal("4.999"),
        True,
    )
    assert executed[0][0] == "search_catalog"
    assert executed[0][1]["max_price"] == assistant_runtime.Decimal("4.999")
    assert executed[0][1]["price_currency"] == "JOD"


def test_vague_budget_is_clarified_before_search() -> None:
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="vague-budget",
                        name="search_catalog",
                        arguments={"query": None, "browse": True},
                    )
                ]
            ),
            AssistantModelTurn(text="How much?"),
        ]
    )

    response = run_assistant_turn(
        object(),
        _user(),
        "بدي اشي رخيص",
        adapter,
    )

    assert response.answer == "شو الحد الأعلى للميزانية بالدينار؟"
    assert response.tools_used == []


def test_query_terms_remove_english_generic_food_words() -> None:
    # "meal" is not a dish, so it must not become a literal catalog query.
    assert _query_terms("find me a meal") == []
    assert _query_terms("show me something to eat") == []


def test_english_generic_food_request_becomes_grounded_browse(monkeypatch) -> None:
    executed = []
    result = CatalogSearchResponse(query="", results=[])

    def execute(session, name, arguments, user):
        executed.append((name, arguments))
        return result

    monkeypatch.setattr(assistant_runtime, "execute_tool", execute)
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="meal-budget",
                        name="search_catalog",
                        arguments={"query": "meal", "max_price": "3"},
                    )
                ]
            ),
            AssistantModelTurn(text="هذه خيارات ضمن ميزانيتك."),
        ]
    )

    run_assistant_turn(object(), _user(), "Find me a meal under 3 JOD", adapter)

    assert executed[0][0] == "search_catalog"
    assert executed[0][1]["browse"] is True
    assert executed[0][1]["query"] is None
    assert executed[0][1]["max_price"] == assistant_runtime.Decimal("2.999")
    assert executed[0][1]["price_currency"] == "JOD"


def test_assistant_chat_forwards_server_history_without_logging_its_contents(
    monkeypatch, caplog
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.assistant_runtime")
    history_user = "private-history-user-marker"
    history_assistant = "private-history-assistant-marker"
    current_message = "private-current-message-marker"
    adapter = ScriptedAdapter([AssistantModelTurn(text="شو بتحب أساعدك؟")])
    conversation = SimpleNamespace(id=uuid.uuid4(), status="active")
    monkeypatch.setattr(
        assistant_routes, "enforce_assistant_rate_limit", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        assistant_routes,
        "create_conversation",
        lambda *args, **kwargs: conversation,
    )
    monkeypatch.setattr(
        assistant_routes,
        "load_history",
        lambda *args, **kwargs: [
            AssistantConversationMessage(role="user", content=history_user),
            AssistantConversationMessage(
                role="assistant", content=history_assistant
            ),
        ],
    )
    monkeypatch.setattr(
        assistant_routes, "append_user_message", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        assistant_routes,
        "append_assistant_message",
        lambda *args, **kwargs: SimpleNamespace(id=uuid.uuid4()),
    )
    request = AssistantChatRequest(message=current_message)

    result = post_assistant_chat(
        request,
        Response(),
        _user(),
        object(),
        adapter,
    )

    messages = adapter.requests[0][0]
    assert result.answer == "شو بتحب أساعدك؟"
    assert [(entry["role"], entry["content"]) for entry in messages[1:]] == [
        ("user", history_user),
        ("assistant", history_assistant),
        ("user", current_message),
    ]
    assert "private-history-user-marker" not in caplog.text
    assert "private-history-assistant-marker" not in caplog.text
    assert "private-current-message-marker" not in caplog.text


def test_assistant_chat_rejects_client_supplied_history() -> None:
    with pytest.raises(ValidationError):
        AssistantChatRequest(message="current turn", history=[])


def test_assistant_chat_rejects_oversized_message() -> None:
    with pytest.raises(ValidationError):
        AssistantChatRequest(message="x" * 2001)


def test_assistant_chat_requires_an_explicitly_configured_adapter() -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))

    with pytest.raises(HTTPException) as error:
        get_assistant_model_adapter(request)

    assert error.value.status_code == 503


def test_assistant_chat_returns_trace_id_without_logging_prompt_or_provider_error(
    monkeypatch, caplog
) -> None:
    sensitive_marker = "private-user-message-marker"

    class FailingAdapter:
        def complete(self, messages, tools, *, context=None):
            del context
            raise RuntimeError(f"provider rejected {sensitive_marker}")

    response = Response()
    monkeypatch.setattr(
        assistant_routes, "enforce_assistant_rate_limit", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        assistant_routes,
        "create_conversation",
        lambda *args, **kwargs: SimpleNamespace(
            id=uuid.uuid4(), status="active"
        ),
    )
    monkeypatch.setattr(
        assistant_routes, "load_history", lambda *args, **kwargs: []
    )
    monkeypatch.setattr(
        assistant_routes, "append_user_message", lambda *args, **kwargs: None
    )

    with pytest.raises(HTTPException) as error:
        post_assistant_chat(
            AssistantChatRequest(message=sensitive_marker),
            response,
            _user(),
            object(),
            FailingAdapter(),
        )

    assert error.value.status_code == 502
    assert len(response.headers["X-Assistant-Trace-ID"]) == 32
    assert sensitive_marker not in caplog.text
    assert "assistant_model_call_failed" in caplog.text
