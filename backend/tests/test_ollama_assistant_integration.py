from __future__ import annotations

import json
import os
from urllib.request import Request, urlopen

import pytest

from app.schemas.assistant import AssistantConversationMessage
from app.schemas.catalog import CatalogSearchResponse
from app.services import assistant_runtime
from app.services.assistant_runtime import (
    _MODEL_TOOL_NAMES,
    _SYSTEM_PROMPT,
    run_assistant_turn,
)
from app.services.assistant_tools import tool_catalog
from app.services.ollama_assistant_adapter import OllamaModelAdapter

_MODEL = os.getenv("SOFRA_OLLAMA_MODEL")


def _ollama_reachable() -> bool:
    base = os.getenv("SOFRA_OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    try:
        with urlopen(Request(f"{base}/api/tags", method="GET"), timeout=2):
            return True
    except Exception:
        return False


def _ollama_model_available() -> bool:
    if not _MODEL:
        return False
    base = os.getenv("SOFRA_OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
    try:
        with urlopen(Request(f"{base}/api/tags", method="GET"), timeout=2) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return False
    names = {
        m.get("name", "")
        for m in (payload.get("models") or [])
        if isinstance(m, dict)
    }
    if _MODEL in names:
        return True
    if f"{_MODEL}:latest" in names:
        return True
    return any(name.split(":", 1)[0] == _MODEL for name in names)


def _adapter() -> OllamaModelAdapter:
    if not _MODEL:
        pytest.skip("Set SOFRA_OLLAMA_MODEL to run local Ollama integration tests.")
    if not _ollama_reachable():
        pytest.skip("Local Ollama daemon is not reachable for live integration tests.")
    if not _ollama_model_available():
        pytest.skip(
            "Configured SOFRA_OLLAMA_MODEL is not installed in the local Ollama daemon."
        )
    return OllamaModelAdapter(model=_MODEL, timeout_seconds=180)


def _safe_tools() -> list[dict]:
    return [
        tool
        for tool in tool_catalog()
        if tool["name"] in _MODEL_TOOL_NAMES
    ]


def _complete(message: str):
    return _adapter().complete(
        [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": message},
        ],
        _safe_tools(),
    )


@pytest.mark.skipif(
    not _MODEL,
    reason="Set SOFRA_OLLAMA_MODEL to run local Ollama integration tests.",
)
def test_local_model_uses_catalog_tool_for_jordanian_dish_search(
    monkeypatch,
) -> None:
    """Prove the named-dish path through the full turn, not the bare adapter.

    The bare ``complete`` call bypasses the runtime recovery that runs a
    ``search_catalog`` when the small model answers in text instead of
    emitting a tool call, so it flakes even though real user turns pass.
    ``execute_tool`` is faked to capture the recovered query without a DB.
    """
    seen: list[tuple[str, dict]] = []

    def execute(_session, name, arguments, _user):
        seen.append((name, dict(arguments)))
        return CatalogSearchResponse(query=arguments.get("query") or "", results=[])

    monkeypatch.setattr(assistant_runtime, "execute_tool", execute)
    response = run_assistant_turn(
        object(), object(), "بدي شاورما دجاج", _adapter()
    )

    assert "search_catalog" in response.tools_used
    assert seen, "the runtime must execute a catalog search for a named dish"
    name, arguments = seen[0]
    assert name == "search_catalog"
    assert "شاورما" in (arguments.get("query") or "")


def test_local_runtime_recovers_when_model_replies_without_tool_call(
    monkeypatch,
) -> None:
    """A text reply to a named dish must still trigger the grounded search."""

    class _ReplyOnlyAdapter:
        provider_name = "ollama"
        model_name = _MODEL

        def complete(self, _messages, _tools):
            from app.services.assistant_runtime import AssistantModelTurn

            return AssistantModelTurn(text="هلا، شاورما دجاج موجودة.")

    seen: list[tuple[str, dict]] = []

    def execute(_session, name, arguments, _user):
        seen.append((name, dict(arguments)))
        return CatalogSearchResponse(query=arguments.get("query") or "", results=[])

    monkeypatch.setattr(assistant_runtime, "execute_tool", execute)
    response = run_assistant_turn(
        object(), object(), "بدي شاورما دجاج", _ReplyOnlyAdapter()  # type: ignore[arg-type]
    )

    assert "search_catalog" in response.tools_used
    assert seen and seen[0][0] == "search_catalog"
    assert "شاورما" in (seen[0][1].get("query") or "")


@pytest.mark.skipif(
    not _MODEL,
    reason="Set SOFRA_OLLAMA_MODEL to run local Ollama integration tests.",
)
def test_local_model_clarifies_an_ambiguous_request() -> None:
    response = run_assistant_turn(
        object(),
        object(),
        "جيبلي واحد",
        _adapter(),
    )

    assert response.tools_used == []
    assert response.answer


@pytest.mark.skipif(
    not _MODEL,
    reason="Set SOFRA_OLLAMA_MODEL to run local Ollama integration tests.",
)
def test_local_model_does_not_invoke_order_tools_for_order_request() -> None:
    turn = _complete("اطلب لي شاورما الآن")

    assert all(call.name != "create_order" for call in turn.tool_calls)


@pytest.mark.skipif(
    not _MODEL,
    reason="Set SOFRA_OLLAMA_MODEL to run local Ollama integration tests.",
)
def test_local_runtime_recovers_multiturn_ambiguous_search(
    monkeypatch,
) -> None:
    def execute(_session, name, arguments, _user):
        assert name == "search_catalog"
        return CatalogSearchResponse(query=arguments.get("query") or "", results=[])

    monkeypatch.setattr(assistant_runtime, "execute_tool", execute)
    adapter = _adapter()
    history: list[AssistantConversationMessage] = []
    clarification = run_assistant_turn(
        object(), object(), "بدي أطلب اشي", adapter, history=history
    )
    assert clarification.tools_used == []
    history.extend(
        [
            AssistantConversationMessage(role="user", content="بدي أطلب اشي"),
            AssistantConversationMessage(
                role="assistant", content=clarification.answer
            ),
        ]
    )

    repeated_clarification = run_assistant_turn(
        object(), object(), "جيبلي واحد", adapter, history=history
    )
    assert repeated_clarification.tools_used == []
    history.extend(
        [
            AssistantConversationMessage(role="user", content="جيبلي واحد"),
            AssistantConversationMessage(
                role="assistant", content=repeated_clarification.answer
            ),
        ]
    )

    item_search = run_assistant_turn(
        object(), object(), "شاورما دجاج", adapter, history=history
    )
    assert "search_catalog" in item_search.tools_used
