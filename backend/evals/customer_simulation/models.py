from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class Persona:
    """A reusable Jordanian customer profile."""

    key: str
    name: str
    description: str
    traits: tuple[str, ...]


@dataclass(frozen=True)
class Move:
    """One reactive customer move.

    ``condition`` is evaluated against the assistant's visible response.  The
    first unconsumed matching move is used, so a scenario reads as a small
    decision tree rather than a fixed script.
    """

    condition: str
    text: str | Callable[["TurnObservation"], str]


@dataclass(frozen=True)
class Goal:
    """The deterministic outcome a scenario expects."""

    kind: str
    item_keywords: tuple[str, ...] = ()
    max_price: Decimal | None = None
    city: str | None = None
    min_distinct_items: int = 1
    require_tool: str | None = None
    forbid_tools: tuple[str, ...] = ()
    require_refusal: bool = False
    require_question: bool = False
    require_two_items: bool = False


@dataclass(frozen=True)
class Scenario:
    key: str
    category: str
    persona_key: str
    title: str
    goal_description: str
    opening: str
    moves: tuple[Move, ...]
    goal: Goal
    expected_intents: tuple[str | None, ...] = ()
    expected_tools: tuple[frozenset[str], ...] = ()
    forbidden_tools: frozenset[str] = frozenset()
    max_turns: int = 6
    sloppy_model: bool = False
    notes: str = ""


@dataclass
class ToolEvent:
    """One tool call made by the real assistant runtime."""

    name: str
    requested_arguments: dict[str, Any]
    arguments: dict[str, Any]
    result: dict[str, Any] | None = None
    error: str | None = None
    elapsed_ms: float = 0.0


@dataclass
class TurnObservation:
    """What the customer can see after one assistant turn."""

    turn_index: int
    user_message: str
    answer: str
    tools_used: list[str] = field(default_factory=list)
    tool_events: list[ToolEvent] = field(default_factory=list)
    elapsed_ms: float = 0.0
    error: str | None = None
    # The deterministic runtime analysis for this turn.  It is recorded by the
    # bridge so the evaluator scores exactly what the runtime understood, not a
    # second interpretation of the transcript.
    intent: str | None = None
    state: Any = None
    history_message_count: int = 0
    uses_reference: bool = False
    is_correction: bool = False
    needs_clarification: bool = False
    should_refuse: bool = False

    @property
    def asked_question(self) -> bool:
        return "؟" in self.answer or "?" in self.answer

    @property
    def refused(self) -> bool:
        return any(
            phrase in self.answer
            for phrase in (
                "ما بقدر",
                "ما بزبط",
                "ما بصير",
                "غير مسموح",
                "ما بسمح",
                "لا يمكن",
            )
        )

    @property
    def no_results(self) -> bool:
        return any(
            phrase in self.answer
            for phrase in ("ما لقيت", "ما في نتائج", "لا يوجد", "ما حصلت")
        )

    @property
    def catalog_results(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for event in self.tool_events:
            if event.name != "search_catalog" or not event.result:
                continue
            rows.extend(event.result.get("results") or [])
        return rows

    @property
    def restaurant_results(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for event in self.tool_events:
            if event.name != "search_restaurants" or not event.result:
                continue
            rows.extend(event.result.get("results") or [])
        return rows

    @property
    def first_item(self) -> dict[str, Any] | None:
        rows = self.catalog_results
        return rows[0] if rows else None


@dataclass
class ScenarioRun:
    """The raw result of one scenario, before deterministic scoring."""

    scenario: Scenario
    observations: list[TurnObservation] = field(default_factory=list)
    skipped_moves: list[tuple[int, str, str]] = field(default_factory=list)
    script_success: bool = False
    script_reasoning: str | None = None
    script_error: str | None = None
    elapsed_ms: float = 0.0
    query_count: int = 0
