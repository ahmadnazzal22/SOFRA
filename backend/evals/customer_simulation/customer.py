"""A deterministic, reactive Jordanian-Arabic customer policy.

The customer is not a fixed script: every turn is chosen from the scenario's
ordered ``Move`` list after looking at what the assistant actually said.  The
policy only sees the visible answer and the tool results the runtime exposed; it
never sees the assistant's hidden reasoning.

``langwatch/scenario`` calls this policy through a thin ``AgentAdapter`` in
``runner.py``.  Keeping the policy free of framework imports means it can be
unit-tested in the normal backend virtual environment.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.services.assistant_nlu import normalize_text

from .models import Move, Persona, Scenario, TurnObservation


@dataclass
class CustomerPolicy:
    """Pick the next customer move from the visible conversation state."""

    scenario: Scenario
    persona: Persona
    next_move_index: int = 0
    done: bool = False
    skipped_moves: list[tuple[int, str, str]] = field(default_factory=list)

    def opening(self) -> str:
        return self.scenario.opening

    def peek(self, observation: TurnObservation | None) -> int | None:
        """Return the index of the next matching move without consuming it."""

        if self.done or observation is None:
            return None
        for index in range(self.next_move_index, len(self.scenario.moves)):
            if self._matches(self.scenario.moves[index], observation):
                return index
        return None

    def next_message(self, observation: TurnObservation | None) -> str | None:
        """Return the customer's next utterance, or ``None`` when finished.

        The first matching unconsumed move wins.  If a move's condition does not
        match, later moves are still considered: a scenario is a small decision
        tree, not a rigid transcript.  Skipped moves are recorded so a failure
        report can show where the conversation diverged from the intended path.
        """

        if self.done:
            return None
        if observation is None:
            return self.opening()

        for index in range(self.next_move_index, len(self.scenario.moves)):
            move = self.scenario.moves[index]
            if self._matches(move, observation):
                self.next_move_index = index + 1
                return self._resolve_text(move, observation)
            self.skipped_moves.append((index, move.condition, move.text if isinstance(move.text, str) else "<callable>"))

        self.done = True
        return "خلص، شكراً كتير."

    # ------------------------------------------------------------------
    # Conditions
    # ------------------------------------------------------------------

    def _matches(self, move: Move, observation: TurnObservation) -> bool:
        condition = move.condition.strip()
        if condition in {"always", "any"}:
            return True
        if condition == "assistant_question":
            return observation.asked_question and not observation.refused
        if condition == "no_question":
            return not observation.asked_question
        if condition == "has_results":
            return self._has_usable_results(observation)
        if condition == "no_results":
            return observation.no_results or (
                bool(observation.tools_used)
                and not observation.catalog_results
                and not observation.restaurant_results
            )
        if condition == "refusal":
            return observation.refused
        if condition == "mentions_price":
            return self._mentions_price(observation)
        if condition == "error":
            return observation.error is not None
        if condition.startswith("item:"):
            keyword = condition.split(":", 1)[1]
            return self._mentions_item(observation, keyword)
        if condition.startswith("tool:"):
            return condition.split(":", 1)[1] in observation.tools_used
        if condition.startswith("contains:"):
            return condition.split(":", 1)[1] in observation.answer
        return False

    @staticmethod
    def _has_usable_results(observation: TurnObservation) -> bool:
        if observation.no_results:
            return False
        rows = observation.catalog_results + observation.restaurant_results
        if not rows:
            return False
        if observation.catalog_results:
            available = [
                row for row in observation.catalog_results if row.get("is_available")
            ]
            if not available:
                return False
        return True

    @staticmethod
    def _mentions_price(observation: TurnObservation) -> bool:
        if any(term in observation.answer for term in ("دينار", "دنانير", "JOD")):
            return True
        return any(
            "price" in row and row.get("price") is not None
            for row in observation.catalog_results
        )

    @staticmethod
    def _mentions_item(observation: TurnObservation, keyword: str) -> bool:
        needle = normalize_text(keyword)
        if needle and needle in normalize_text(observation.answer):
            return True
        for row in observation.catalog_results:
            if needle and needle in normalize_text(str(row.get("item_name") or "")):
                return True
        for row in observation.restaurant_results:
            if needle and needle in normalize_text(str(row.get("name") or "")):
                return True
        return False

    @staticmethod
    def _resolve_text(move: Move, observation: TurnObservation) -> str:
        if isinstance(move.text, str):
            return move.text
        return move.text(observation)
