"""Optional LangGraph-based conversation orchestration adapter.

This module integrates stateful orchestration where it improves the current
implementation without replacing SOFRA's existing deterministic NLU, tool
validation, authorization, and server-side business rules. It is optional and
only used when `langgraph` is installed and explicitly enabled.
"""

from __future__ import annotations

import logging
from typing import Any, TypedDict

from sqlalchemy.orm import Session

from app.models.identity import User
from app.schemas.assistant import AssistantChatResponse, AssistantConversationMessage
from app.services.assistant_runtime import run_assistant_turn

logger = logging.getLogger(__name__)


class AssistantGraphState(TypedDict, total=False):
    message: str
    history: list[AssistantConversationMessage]
    trace_id: str | None
    intent: str | None
    needs_clarification: bool
    refused: bool
    tools_used: list[str]
    answer: str | None
    result: AssistantChatResponse


def is_langgraph_available() -> bool:
    try:
        import langgraph  # noqa: F401
    except Exception:
        return False
    return True


def _analyze_node(
    state: AssistantGraphState, session: Session, user: User, adapter: Any
) -> AssistantGraphState:
    # Delegate to the canonical runtime to avoid duplicate business logic.
    result = run_assistant_turn(
        session,
        user,
        state["message"],
        adapter,
        history=state.get("history"),
        trace_id=state.get("trace_id"),
    )
    state["result"] = result
    state["answer"] = result.answer
    state["tools_used"] = list(result.tools_used)
    return state


def run_assistant_turn_with_graph(
    session: Session,
    user: User,
    message: str,
    adapter: Any | None = None,
    *,
    history: list[AssistantConversationMessage] | None = None,
    trace_id: str | None = None,
) -> AssistantChatResponse:
    """Run the assistant through a LangGraph StateGraph when available.

    The graph currently models explicit orchestration stages (analyze/decide/
    execute/respond) while delegating execution to the canonical runtime. This
    provides a safe integration point for future persistent checkpoints,
    interrupts, and human-confirmation gates without duplicating security logic.
    """
    try:
        from langgraph.graph import END, START, StateGraph
    except Exception:
        logger.info("assistant_langgraph_unavailable_falling_back")
        return run_assistant_turn(
            session, user, message, adapter, history=history, trace_id=trace_id
        )

    graph = StateGraph(AssistantGraphState)

    def analyze(state: AssistantGraphState) -> AssistantGraphState:
        return _analyze_node(state, session, user, adapter)

    def respond(state: AssistantGraphState) -> AssistantGraphState:
        return state

    graph.add_node("analyze_and_execute", analyze)
    graph.add_node("respond", respond)
    graph.add_edge(START, "analyze_and_execute")
    graph.add_edge("analyze_and_execute", "respond")
    graph.add_edge("respond", END)
    app = graph.compile()
    final_state = app.invoke(
        {
            "message": message,
            "history": list(history or []),
            "trace_id": trace_id,
            "tools_used": [],
        }
    )
    result = final_state.get("result")
    if isinstance(result, AssistantChatResponse):
        return result
    # Fallback safety: should not happen.
    return run_assistant_turn(
        session, user, message, adapter, history=history, trace_id=trace_id
    )
