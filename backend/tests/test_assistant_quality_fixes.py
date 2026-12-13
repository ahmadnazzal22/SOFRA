from __future__ import annotations

"""Regression tests for assistant quality fixes.

These cover the customer-order lookup boundary, the catalog recovery path and
the emoji policy. They use no database, model or network.
"""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services import assistant_tools
from app.services.assistant_runtime import (
    _enforce_answer_policy,
    run_assistant_turn,
)
from app.services.assistant_runtime import AssistantModelTurn


class _CatalogResult:
    def __init__(self, rows):
        self._rows = rows

    def model_dump(self, mode="json"):
        return {"query": "شاورما دجاج", "results": self._rows}


class _ScriptedAdapter:
    def __init__(self, turns):
        self.turns = iter(turns)
        self.requests = []

    def complete(self, messages, tools):
        self.requests.append((messages, tools))
        return next(self.turns)


def _user():
    return SimpleNamespace(id=uuid.uuid4(), global_role=SimpleNamespace(key="customer"))


def _row():
    return {
        "item_name": "شاورما دجاج",
        "price": "2.500",
        "currency": "JOD",
        "brand_name": "شاورما تايم",
        "branch_name": "فرع الزرقاء",
    }


def test_missing_customer_order_stays_a_404(monkeypatch) -> None:
    def missing(session, user, order_id):
        raise HTTPException(status_code=404, detail="Order not found.")

    def store_lookup(*args, **kwargs):
        pytest.fail("A customer lookup must not fall through to the store lookup.")

    monkeypatch.setattr(assistant_tools, "get_customer_order", missing)
    monkeypatch.setattr(assistant_tools, "get_store_order", store_lookup)

    with pytest.raises(HTTPException) as error:
        assistant_tools.execute_tool(
            object(),
            "track_order",
            {"order_id": str(uuid.uuid4())},
            _user(),
        )

    assert error.value.status_code == 404


def test_recovered_search_corrects_a_model_that_denies_the_item(monkeypatch) -> None:
    def execute(session, name, arguments, user):
        return _CatalogResult([_row()])

    monkeypatch.setattr(
        "app.services.assistant_runtime.execute_tool", execute
    )
    adapter = _ScriptedAdapter(
        [AssistantModelTurn(text="ما لقيتلك شاورما دجاج، جرب غيرها.")]
    )

    response = run_assistant_turn(
        object(), _user(), "بدي شاورما دجاج", adapter
    )

    assert "شاورما دجاج" in response.answer
    assert "2.50" in response.answer
    assert "ما لقيت" not in response.answer
    assert response.tools_used == ["search_catalog"]


def test_a_turn_timeout_returns_504_instead_of_hanging() -> None:
    import time

    class SlowAdapter:
        def complete(self, messages, tools):
            time.sleep(0.05)
            return AssistantModelTurn(text="late")

    with pytest.raises(HTTPException) as error:
        run_assistant_turn(
            object(),
            _user(),
            "شو بتنصحني آكل؟",
            SlowAdapter(),
            deadline_seconds=0.01,
        )

    assert error.value.status_code == 504


def test_failed_memory_read_rolls_back_the_session(monkeypatch) -> None:
    class Session:
        rolled_back = False

        def rollback(self):
            self.rolled_back = True

    def broken(*args, **kwargs):
        raise RuntimeError("memory table missing")

    monkeypatch.setattr(
        "app.services.assistant_runtime.get_relevant_memories_for_prompt", broken
    )
    adapter = _ScriptedAdapter([AssistantModelTurn(text="أهلاً!")])
    session = Session()

    run_assistant_turn(session, _user(), "شو عندكم اليوم", adapter)

    assert session.rolled_back is True


def test_a_recommendation_without_a_tool_call_still_consults_the_catalog(
    monkeypatch,
) -> None:
    executed = []

    def execute(session, name, arguments, user):
        executed.append(arguments)
        return _CatalogResult([_row()])

    monkeypatch.setattr(
        "app.services.assistant_runtime.execute_tool", execute
    )
    adapter = _ScriptedAdapter(
        [AssistantModelTurn(text="بس بس بدون اسم معين؟")]
    )

    response = run_assistant_turn(
        object(), _user(), "بدي اشي زاكي ومو غالي", adapter
    )

    assert executed and executed[0]["browse"] is True
    assert response.tools_used == ["search_catalog"]
    assert "شاورما دجاج" in response.answer


def test_tracking_without_an_order_id_asks_a_specific_question() -> None:
    adapter = _ScriptedAdapter(
        [AssistantModelTurn(text="أرجعلك معلومة، هل يمكنك مساعدتي؟")]
    )

    response = run_assistant_turn(object(), _user(), "وين طلبي؟", adapter)

    assert "طلب" in response.answer
    assert "أرجعلك" not in response.answer


def test_ungrounded_invented_items_are_replaced_with_real_rows(monkeypatch) -> None:
    def execute(session, name, arguments, user):
        return _CatalogResult([_row()])

    monkeypatch.setattr(
        "app.services.assistant_runtime.execute_tool", execute
    )
    adapter = _ScriptedAdapter(
        [AssistantModelTurn(text="عندنا كعك وعصافير وشوكولاتة، شو بتحب؟")]
    )

    response = run_assistant_turn(
        object(), _user(), "شو عندكم من حلويات؟", adapter
    )

    assert "شاورما دجاج" in response.answer
    assert "كعك" not in response.answer
    assert "عصافير" not in response.answer


def test_clear_catalog_search_uses_grounded_catalog_answer(monkeypatch) -> None:
    # Fast deterministic path: clear item search returns real catalog rows
    # without calling the model (safer and faster).
    def execute(session, name, arguments, user):
        return _CatalogResult([_row()])

    monkeypatch.setattr(
        "app.services.assistant_runtime.execute_tool", execute
    )

    class _BoomAdapter:
        def complete(self, messages, tools):
            raise AssertionError("model must not be called for clear catalog search")

    response = run_assistant_turn(
        object(), _user(), "بدي شاورما دجاج", _BoomAdapter()
    )

    assert "شاورما دجاج" in response.answer
    assert "2.50" in response.answer
    assert response.answer_source == "policy"
    assert response.tools_used == ["search_catalog"]


def test_foreign_script_noise_is_removed_from_an_arabic_reply() -> None:
    corrected = _enforce_answer_policy(
        "مرحبا بك! 咋样，有什么我可以帮忙的吗؟",
        facts=[],
        searched_catalog=False,
        trace_id="test",
    )
    assert "咋" not in corrected
    assert "有什么" not in corrected
    assert "مرحبا بك" in corrected


@pytest.mark.parametrize(
    "answer",
    [
        "شكراً لسؤالك 😍🔥",
        "سعرها 2.50 د.أ 😍",
        "صار في خطأ بالطلب 😔",
        "الطلب ملغى 🙏",
    ],
)
def test_emoji_policy_keeps_at_most_one_and_none_in_formal_context(answer) -> None:
    corrected = _enforce_answer_policy(
        answer,
        facts=[],
        searched_catalog=False,
        trace_id="test",
    )
    emoji_count = sum(
        1
        for char in corrected
        if ord(char) > 0x2100
    )
    if "د.أ" in answer or "خطأ" in answer or "ملغى" in answer:
        assert emoji_count == 0, corrected
    else:
        assert emoji_count == 1, corrected


def _sweet_row() -> dict:
    return {
        "item_name": "حلويات عربية",
        "price": "24.000",
        "currency": "JOD",
        "brand_name": "حلويات إبراهيم القاضي",
        "branch_name": "فرع تجريبي 1",
    }


def test_sweets_question_shows_real_catalog_rows(monkeypatch) -> None:
    calls = []

    def execute(session, name, arguments, user):
        calls.append((name, dict(arguments)))
        return _CatalogResult([_sweet_row()])

    monkeypatch.setattr(
        "app.services.assistant_runtime.execute_tool", execute
    )
    adapter = _ScriptedAdapter(
        [AssistantModelTurn(text="أكيد في عنا حلويات كتير! شو بتحب تختار؟")]
    )

    response = run_assistant_turn(
        object(), _user(), "شو عندكم من حلويات؟", adapter
    )

    assert calls and calls[0][0] == "search_catalog"
    assert "حلويات عربية" in response.answer
    assert "24.00" in response.answer
    assert "د.أ" in response.answer
    assert response.answer_source == "policy"


def test_sweets_empty_catalog_does_not_invent_a_price(monkeypatch) -> None:
    def execute(session, name, arguments, user):
        return _CatalogResult([])

    monkeypatch.setattr(
        "app.services.assistant_runtime.execute_tool", execute
    )
    adapter = _ScriptedAdapter(
        [AssistantModelTurn(text="حلويات عربية بـ 24 دينار، شو بتحب؟")]
    )

    response = run_assistant_turn(
        object(), _user(), "شو عندكم من حلويات؟", adapter
    )

    assert "24" not in response.answer
    assert "حلويات عربية" not in response.answer


def test_sweets_tool_failure_does_not_invent_rows(monkeypatch) -> None:
    def execute(session, name, arguments, user):
        raise RuntimeError("catalog down")

    monkeypatch.setattr(
        "app.services.assistant_runtime.execute_tool", execute
    )
    adapter = _ScriptedAdapter(
        [AssistantModelTurn(text="عندنا كنافة بـ 8 دنانير")]
    )

    response = run_assistant_turn(
        object(), _user(), "شو عندكم من حلويات؟", adapter
    )

    assert "8" not in response.answer


def test_fast_prefetch_skips_model_for_clear_catalog_search(monkeypatch) -> None:
    calls = []
    def execute(session, name, arguments, user):
        calls.append((name, dict(arguments)))
        return _CatalogResult([_row()])
    monkeypatch.setattr("app.services.assistant_runtime.execute_tool", execute)
    class _BoomAdapter:
        def complete(self, messages, tools):
            raise AssertionError("model must not be called on fast path")
    response = run_assistant_turn(object(), _user(), "بدي شاورما دجاج", _BoomAdapter())
    assert calls and calls[0][0] == "search_catalog"
    assert "شاورما دجاج" in response.answer
    assert response.answer_source == "policy"
