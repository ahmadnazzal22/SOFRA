"""Regression tests for the recovered catalog search query.

The deterministic recovery path used to join ``_query_terms`` and drop every
decimal token. That erased sizes ("50 جم", "8 قطع") and price bounds
("أكثر من 5", "أقل من 1") before the catalog search could parse them.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.schemas.assistant import AssistantChatResponse
from app.schemas.catalog import CatalogSearchResponse
from app.services import assistant_runtime
from app.services.assistant_runtime import (
    AssistantModelTurn,
    _looks_like_catalog_query,
    _search_query_text,
    run_assistant_turn,
)


class TextOnlyAdapter:
    """A model that returns no tool call, so the recovery path builds the query."""

    def complete(self, messages, tools):
        return AssistantModelTurn(text="لم أجد نتائج.")

    def tools_for(self, *args, **kwargs):  # pragma: no cover - interface guard
        return []


def _user():
    return SimpleNamespace(id="customer-id")


def _capture_search(monkeypatch):
    captured: list[tuple[str, dict]] = []

    def execute(session, name, arguments, user):
        captured.append((name, dict(arguments)))
        query = str(arguments.get("query") or "")
        return CatalogSearchResponse(query=query, results=[])

    monkeypatch.setattr(assistant_runtime, "execute_tool", execute)
    return captured


def test_search_query_text_keeps_quantity_and_unit():
    text = _search_query_text("تتبيلة دقة 50 جم")
    assert "50" in text
    assert "جم" in text


def test_search_query_text_keeps_price_operator_and_value():
    assert "أكثر من 5" in _search_query_text("الكوكيز أكثر من 5")
    assert "أقل من 1" in _search_query_text("الخبز أقل من 1")


def test_search_query_text_keeps_item_count():
    assert "8" in _search_query_text("بروستد 8 قطع")


def test_search_query_text_keeps_synonym_and_suffix():
    assert _search_query_text("بدي حلويات") == "حلويات"
    assert _search_query_text("عندكم مشروبات باردة؟") == "مشروبات باردة"
    assert "اكثر من 5" in _search_query_text("الكوكيز اكثر من 5")


def test_catalog_query_detector_covers_category_size_and_price():
    for message in (
        "ما عندك حلويات؟",
        "شو عندك مشروبات؟",
        "تتبيلة دقة 50 جم",
        "الكوكيز أكثر من 5",
        "الخبز أقل من 1",
        "بروستد 8 قطع",
        "عندكم مشروبات باردة؟",
    ):
        assert _looks_like_catalog_query(message), message


def test_catalog_query_detector_ignores_order_questions():
    assert not _looks_like_catalog_query("وين طلبي؟")
    assert not _looks_like_catalog_query("شو بدي آكل؟")


class NeverCalledAdapter:
    def complete(self, *args, **kwargs):
        pytest.fail("the fast catalog path must not wait for a model round")


def test_fast_path_skips_model_for_concrete_queries(monkeypatch):
    for message, expected in (
        ("تتبيلة دقة 50 جم", "50"),
        ("الكوكيز أكثر من 5", "أكثر من 5"),
        ("بروستد 8 قطع", "8"),
        ("شو عندك مشروبات؟", "مشروبات"),
        ("ما عندك حلويات؟", "حلويات"),
    ):
        captured = _capture_search(monkeypatch)
        run_assistant_turn(object(), _user(), message, NeverCalledAdapter())
        assert captured, message
        _, arguments = captured[0]
        assert expected in str(arguments["query"]), message


def test_negated_request_does_not_search(monkeypatch):
    for message in ("مش بدي حلويات", "ما بدي شاورما"):
        captured = _capture_search(monkeypatch)
        response = run_assistant_turn(
            object(), _user(), message, NeverCalledAdapter()
        )
        assert "ما رح أبحث" in response.answer, message
        assert captured == [], message


def test_recovered_search_keeps_full_product_phrase(monkeypatch):
    captured = _capture_search(monkeypatch)
    adapter = TextOnlyAdapter()

    response = run_assistant_turn(
        object(), _user(), "تتبيلة دقة 50 جم", adapter, trace_id="trace-1"
    )

    assert isinstance(response, AssistantChatResponse)
    assert captured, "the recovery path must call search_catalog"
    name, arguments = captured[0]
    assert name == "search_catalog"
    assert "50" in str(arguments["query"])


def test_recovered_search_keeps_price_constraint(monkeypatch):
    captured = _capture_search(monkeypatch)
    adapter = TextOnlyAdapter()

    run_assistant_turn(object(), _user(), "الكوكيز أكثر من 5", adapter, trace_id="trace-2")

    assert captured
    name, arguments = captured[0]
    assert name == "search_catalog"
    assert "أكثر من 5" in str(arguments["query"])


def test_recovered_search_keeps_bread_price_constraint(monkeypatch):
    captured = _capture_search(monkeypatch)
    adapter = TextOnlyAdapter()

    run_assistant_turn(object(), _user(), "الخبز أقل من 1", adapter, trace_id="trace-3")

    assert captured
    _, arguments = captured[0]
    assert "أقل من 1" in str(arguments["query"])

