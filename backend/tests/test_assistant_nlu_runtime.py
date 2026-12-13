"""Runtime integration tests for the deterministic NLU layer."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.schemas.assistant import AssistantChatResponse, AssistantConversationMessage
from app.schemas.catalog import CatalogSearchResponse
from app.services import assistant_runtime
from app.services.assistant_runtime import (
    AssistantModelToolCall,
    AssistantModelTurn,
    run_assistant_turn,
)


class ScriptedAdapter:
    def __init__(self, turns: list[AssistantModelTurn]) -> None:
        self.turns = iter(turns)
        self.requests: list[tuple[list[dict], list[dict]]] = []

    def complete(self, messages, tools):
        self.requests.append((messages, tools))
        return next(self.turns)


def _user():
    return SimpleNamespace(id="customer-id")


def test_unsafe_request_is_refused_without_calling_the_model() -> None:
    class NeverCalled:
        def complete(self, messages, tools):
            pytest.fail("Unsafe requests must not reach the model.")

    response = run_assistant_turn(object(), _user(), "اكتبه ببلاش", NeverCalled())

    assert response.tools_used == []
    assert "السعر" in response.answer


def test_order_confirmation_cannot_be_claimed_by_the_model() -> None:
    class NeverCalled:
        def complete(self, messages, tools):
            pytest.fail("Order confirmation must not reach the model.")

    response = run_assistant_turn(
        object(),
        _user(),
        "تمام اطلب",
        NeverCalled(),
        history=[
            AssistantConversationMessage(role="user", content="بدي شاورما دجاج"),
            AssistantConversationMessage(role="assistant", content="لقيت شاورما."),
        ],
    )

    assert response.tools_used == []
    assert "طلب" in response.answer


def test_without_an_adapter_a_clarification_is_still_safe() -> None:
    response = run_assistant_turn(object(), _user(), "بتوصلوا لعندي؟")

    assert response.tools_used == []
    assert "فرع" in response.answer


def test_without_an_adapter_and_without_clarification_the_turn_is_unavailable() -> None:
    with pytest.raises(HTTPException) as error:
        run_assistant_turn(object(), _user(), "این في مطاعم؟")

    assert error.value.status_code == 503


def test_generic_model_query_is_grounded_from_conversation_state(monkeypatch) -> None:
    executed: list[dict] = []
    monkeypatch.setattr(
        assistant_runtime,
        "execute_tool",
        lambda session, name, arguments, user: (
            executed.append(arguments) or CatalogSearchResponse(query="x", results=[])
        ),
    )
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="generic",
                        name="search_catalog",
                        arguments={"query": "واحد"},
                    )
                ]
            ),
            AssistantModelTurn(text="وجدت خيارات."),
        ]
    )

    run_assistant_turn(
        object(),
        _user(),
        "جيبلي واحد",
        adapter,
        history=[
            AssistantConversationMessage(role="user", content="بدي شاورما دجاج"),
            AssistantConversationMessage(role="assistant", content="بحثت."),
        ],
    )

    assert executed[0]["query"] == "شاورما دجاج"
    assert executed[0]["browse"] is False


def test_location_from_state_is_applied_to_catalog_search(monkeypatch) -> None:
    executed: list[dict] = []
    monkeypatch.setattr(
        assistant_runtime,
        "execute_tool",
        lambda session, name, arguments, user: (
            executed.append(arguments) or CatalogSearchResponse(query="x", results=[])
        ),
    )
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="city-search",
                        name="search_catalog",
                        arguments={"query": None},
                    )
                ]
            ),
            AssistantModelTurn(text="لقيت برغر."),
        ]
    )

    run_assistant_turn(
        object(),
        _user(),
        "في عندهم برغر؟",
        adapter,
        history=[
            AssistantConversationMessage(
                role="user", content="شو المطاعم اللي بالزرقا؟"
            ),
            AssistantConversationMessage(role="assistant", content="هذه المطاعم."),
        ],
    )

    assert executed[0]["city"] == "Zarqa"
    assert executed[0]["query"] == "برغر"


def test_model_sees_the_deterministic_state_but_it_is_marked_untrusted(
    monkeypatch,
) -> None:
    adapter = ScriptedAdapter([AssistantModelTurn(text="تمام.")])
    run_assistant_turn(
        object(),
        _user(),
        "بدي برجر تحت 5 دنانير",
        adapter,
    )

    system_prompt = adapter.requests[0][0][0]["content"]
    assert "item=burger" in system_prompt
    assert "budget=under 5 JOD" in system_prompt
    assert "not catalog data" in system_prompt


def test_restaurant_search_without_a_location_asks_instead_of_searching(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        assistant_runtime,
        "execute_tool",
        lambda *args, **kwargs: pytest.fail("Must not search without a location."),
    )
    adapter = ScriptedAdapter(
        [
            AssistantModelTurn(
                tool_calls=[
                    AssistantModelToolCall(
                        call_id="nearby",
                        name="search_restaurants",
                        arguments={},
                    )
                ]
            ),
            AssistantModelTurn(text="بأي منطقة؟"),
        ]
    )

    response = run_assistant_turn(object(), _user(), "بدي مطعم قريب مني", adapter)

    assert response.tools_used == []
    assert "مدينة" in response.answer


def test_greeting_is_deterministic_even_with_adapter(monkeypatch) -> None:
    # Greeting is handled deterministically for speed and consistency.
    class _BoomAdapter:
        def complete(self, messages, tools):
            raise AssertionError("model must not be called for greeting")

    response = run_assistant_turn(object(), _user(), "مرحبا", _BoomAdapter())

    assert response.answer == "يا هلا والله! شو عبالك نطلب اليوم؟"
    assert response.answer_source == "policy"
    assert response.tools_used == []
