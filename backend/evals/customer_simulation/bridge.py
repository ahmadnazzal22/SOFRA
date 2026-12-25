"""Bridge the real SOFRA assistant runtime into a customer simulation turn.

The bridge deliberately calls the production ``run_assistant_turn`` path,
including its deterministic NLU, argument grounding, tool validation, tool
execution, and response assembly.  Only the model provider is replaced: no
local model runtime is available on this machine, so a deterministic
tool-calling stand-in (``reference_model.py``) implements the same
``complete(messages, tools)`` contract.

Tool calls and results are recorded by wrapping the runtime's own
``execute_tool`` entry point.  The wrapper sees the *grounded* arguments the
runtime actually executed and the raw arguments the model requested, which is
what makes it possible to audit grounding and repair.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.schemas.assistant import AssistantConversationMessage
from app.services import assistant_runtime
from app.services.assistant_nlu import AnalyzedTurn, ConversationTracker
from app.services.assistant_runtime import AssistantModelTurn, run_assistant_turn

from .catalog_vocabulary import CatalogVocabulary
from .models import Scenario, ToolEvent, TurnObservation
from .reference_model import ReferenceToolCallingModel

_MAX_HISTORY_MESSAGES = 8


@dataclass
class SimulationContext:
    """Everything recorded while one scenario runs."""

    scenario: Scenario
    vocabulary: CatalogVocabulary
    observations: list[TurnObservation] = field(default_factory=list)
    tool_events: list[ToolEvent] = field(default_factory=list)
    current_tool_events: list[ToolEvent] = field(default_factory=list)
    pending_requests: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    requested_calls: list[Any] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    last_branch_id: str | None = None
    current_quantity: int | None = None
    last_state: Any = None
    last_intent: str | None = None
    query_count: int = 0
    started_at: float = field(default_factory=time.perf_counter)
    finished_at: float | None = None

    def begin_turn(self) -> None:
        self.current_tool_events = []

    def pop_requested(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        for index, (requested_name, requested_arguments) in enumerate(
            self.pending_requests
        ):
            if requested_name == name:
                self.pending_requests.pop(index)
                return copy.deepcopy(requested_arguments)
        return copy.deepcopy(arguments)

    def absorb_tool_result(self, name: str, data: dict[str, Any]) -> None:
        rows = data.get("results")
        if not isinstance(rows, list) or not rows:
            return
        first = rows[0]
        if isinstance(first, dict):
            branch_id = first.get("branch_id")
            if branch_id:
                self.last_branch_id = str(branch_id)

    def finish(self) -> None:
        self.finished_at = time.perf_counter()

    @property
    def elapsed_ms(self) -> float:
        end = self.finished_at or time.perf_counter()
        return (end - self.started_at) * 1000


class RecordingAdapter:
    """Record the raw tool calls a model requested before runtime grounding."""

    def __init__(self, inner: Any, context: SimulationContext) -> None:
        self.inner = inner
        self.context = context

    def complete(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]):
        turn = self.inner.complete(messages, tools)
        validated = AssistantModelTurn.model_validate(turn)
        for call in validated.tool_calls:
            self.context.pending_requests.append(
                (call.name, copy.deepcopy(call.arguments))
            )
        return turn


class QueryCounter:
    """Count SQL statements issued while a scenario runs."""

    def __init__(self, engine: Engine, context: SimulationContext) -> None:
        self.engine = engine
        self.context = context

    def __enter__(self) -> "QueryCounter":
        event.listen(self.engine, "before_cursor_execute", self._on_execute)
        return self

    def __exit__(self, *exc_info: object) -> None:
        event.remove(self.engine, "before_cursor_execute", self._on_execute)

    def _on_execute(self, *args: object) -> None:
        self.context.query_count += 1


def history_from_messages(
    messages: list[dict[str, Any]],
) -> list[AssistantConversationMessage]:
    """Convert scenario messages into the assistant API's history shape.

    The real HTTP request accepts at most eight alternating messages and ends
    with an assistant message.  The simulator applies the same bound so the
    runtime sees realistic context pressure instead of an unbounded transcript.
    """

    if not messages:
        return []
    prior = messages[:-1]
    history: list[AssistantConversationMessage] = []
    for message in prior:
        role = message.get("role")
        content = message.get("content")
        if role not in {"user", "assistant"} or not isinstance(content, str):
            continue
        content = content.strip()
        if not content:
            continue
        history.append(
            AssistantConversationMessage(
                role=role,
                content=content[:2000],
            )
        )
    if len(history) > _MAX_HISTORY_MESSAGES:
        history = history[-_MAX_HISTORY_MESSAGES:]
    while history and history[0].role != "user":
        history = history[1:]
    return history


def _runtime_analysis(
    history: list[AssistantConversationMessage], message: str
) -> AnalyzedTurn:
    """Reproduce the runtime's own history replay for this turn."""

    tracker = ConversationTracker()
    for entry in history:
        if entry.role == "user":
            tracker.apply(entry.content)
    return tracker.apply(message)


def _safe_error_answer(tool_name: str, error: Exception) -> str:
    del error
    if tool_name == "track_order":
        return "ما لقيت طلباً بهذا الرقم. تأكد من رقم الطلب أو أعطني الرقم الصحيح."
    if tool_name == "check_delivery":
        return "ما قدرت أفحص التوصيل لهذا الفرع. ممكن تأكد لي الفرع أو الموقع؟"
    if tool_name in {"search_catalog", "search_restaurants"}:
        return "ما قدرت أبحث في الكتالوج الآن. ممكن تعيد طلبك بعد شوي؟"
    return "صار في مشكلة تقنية. ممكن تعيد طلبك؟"


class AssistantBridge:
    """Run one real assistant turn and record everything the evaluator needs."""

    def __init__(
        self,
        engine: Engine,
        context: SimulationContext,
        user: Any | None = None,
    ) -> None:
        self.engine = engine
        self.context = context
        self.user = user or type(
            "Customer",
            (),
            {
                "id": uuid4(),
                "global_role": type("Role", (), {"key": "customer"})(),
            },
        )()

    def answer(
        self,
        message: str,
        history: list[AssistantConversationMessage],
    ) -> TurnObservation:
        self.context.begin_turn()
        analysis = _runtime_analysis(history, message)
        self.context.current_quantity = analysis.state.quantity
        self.context.last_state = analysis.state
        self.context.last_intent = analysis.intent
        model = ReferenceToolCallingModel(self.context)
        adapter = RecordingAdapter(model, self.context)
        started_at = time.perf_counter()
        error: str | None = None
        answer = ""
        tools_used: list[str] = []

        with QueryCounter(self.engine, self.context):
            with Session(self.engine) as session:
                # The simulator must never write to the test database.  A
                # read-only transaction makes an accidental write fail loudly
                # instead of silently mutating shared fixtures.
                session.execute(text("SET TRANSACTION READ ONLY"))
                try:
                    with patch.object(
                        assistant_runtime,
                        "execute_tool",
                        install_tool_recorder(self.context),
                    ):
                        response = run_assistant_turn(
                            session,
                            self.user,
                            message,
                            adapter=adapter,
                            history=history,
                        )
                    answer = response.answer
                    tools_used = list(response.tools_used)
                except HTTPException as exc:
                    error = f"HTTP {exc.status_code}: {exc.detail}"
                    self.context.errors.append(error)
                    answer = _safe_error_answer(
                        self.context.current_tool_events[-1].name
                        if self.context.current_tool_events
                        else "",
                        exc,
                    )
                except Exception as exc:  # pragma: no cover - defensive
                    error = f"{type(exc).__name__}: {exc}"
                    self.context.errors.append(error)
                    answer = _safe_error_answer(
                        self.context.current_tool_events[-1].name
                        if self.context.current_tool_events
                        else "",
                        exc,
                    )
                finally:
                    session.rollback()

        elapsed_ms = (time.perf_counter() - started_at) * 1000
        observation = TurnObservation(
            turn_index=len(self.context.observations),
            user_message=message,
            answer=answer,
            tools_used=tools_used,
            tool_events=list(self.context.current_tool_events),
            elapsed_ms=elapsed_ms,
            error=error,
            intent=analysis.intent,
            state=analysis.state,
            history_message_count=len(history),
            uses_reference=analysis.uses_reference,
            is_correction=analysis.is_correction,
            needs_clarification=analysis.state.needs_clarification,
            should_refuse=analysis.should_refuse,
        )
        self.context.observations.append(observation)
        self.context.tool_events.extend(observation.tool_events)
        return observation


def install_tool_recorder(
    context: SimulationContext,
) -> Any:
    """Return a replacement for ``assistant_runtime.execute_tool``.

    The replacement delegates to the real function and records both the
    requested and the grounded arguments.  It is installed with
    ``unittest.mock.patch.object`` for the duration of one turn.
    """

    real_execute_tool = assistant_runtime.execute_tool

    def execute_tool(session, tool_name, arguments, user):  # type: ignore[no-untyped-def]
        requested = context.pop_requested(tool_name, arguments)
        started_at = time.perf_counter()
        try:
            result = real_execute_tool(session, tool_name, arguments, user)
        except Exception as exc:
            context.current_tool_events.append(
                ToolEvent(
                    name=tool_name,
                    requested_arguments=requested,
                    arguments=copy.deepcopy(arguments),
                    error=f"{type(exc).__name__}: {exc}",
                    elapsed_ms=(time.perf_counter() - started_at) * 1000,
                )
            )
            raise
        data = result.model_dump(mode="json")
        context.current_tool_events.append(
            ToolEvent(
                name=tool_name,
                requested_arguments=requested,
                arguments=copy.deepcopy(arguments),
                result=data,
                elapsed_ms=(time.perf_counter() - started_at) * 1000,
            )
        )
        context.absorb_tool_result(tool_name, data)
        return result

    return execute_tool
