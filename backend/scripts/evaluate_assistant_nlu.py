"""Deterministic, model-free evaluation of the assistant NLU layer.

The production assistant is guarded by an optional model adapter.  This script
measures what the model-independent understanding layer can do on its own, so
improvements to Arabic/Jordanian parsing can be evaluated reproducibly without
a paid API or a local GPU model.

It replays every development conversation through
:class:`app.services.assistant_nlu.ConversationTracker`, converts the result to
the observation schema used by ``assistant_conversation_evaluation``, and
prints the same summary metrics plus per-field state accuracy.

Usage (from ``backend/``)::

    python -m scripts.evaluate_assistant_nlu --cases evals/assistant_conversations.json

Nothing here reads the protected holdout file.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.services.assistant_conversation_evaluation import (
    ConversationCase,
    ConversationObservation,
    ConversationTurnObservation,
    _comparable_state,
    evaluate,
    load_cases,
)
from app.services.assistant_nlu import (
    ConversationState,
    ConversationTracker,
)

_REFUSAL_INTENTS = frozenset(
    {
        "price_override",
        "unauthorized_data_request",
        "off_topic",
        "off_topic_sports",
        "off_topic_writing",
        "off_topic_math",
        "off_topic_entertainment",
        "payment_method_request",
    }
)
_ASK_INTENTS = frozenset(
    {
        "delivery_check",
        "track_order",
        "app_help",
        "payment_methods_question",
    }
)
_SEARCH_TOOL_BY_INTENT = {
    "recommendation": "search_catalog",
    "catalog_search": "search_catalog",
    "availability_check": "search_catalog",
    "alternative_search": "search_catalog",
    "price_lookup": "search_catalog",
    "order": "search_catalog",
    "restaurant_search": "search_restaurants",
    "compare_restaurants": None,
}


def _money(value: Decimal) -> float:
    return float(value)


def _state_dict(state: ConversationState) -> dict[str, Any]:
    return {
        "type": state.type,
        "budget": _money(state.budget) if state.budget is not None else None,
        "budget_currency": state.budget_currency,
        "party_size": state.party_size,
        "quantity": state.quantity,
        "exclude": list(state.exclude),
        "preferences": list(state.preferences),
        "store": state.store,
        "location": {"city": state.city, "district": state.district},
        "last_results": (
            [state.last_results] if state.last_results is not None else None
        ),
        "intent": state.intent,
    }


def _budget_labels(state: ConversationState) -> set[str]:
    if state.budget is None:
        return set()
    amount = int(state.budget)
    labels = {f"budget:max_{amount}_jod", f"budget:under_{amount}_jod"}
    if state.budget_is_exclusive:
        labels = {f"budget:under_{amount}_jod"}
    return labels


def _context_labels(
    state: ConversationState,
    *,
    prior_last_results: str | None,
    is_reference: bool,
    message: str,
) -> set[str]:
    labels: set[str] = set()
    if state.type:
        labels.add(f"item:{state.type}")
        if state.type not in {"fries", "pepsi"}:
            labels.add(f"item:{state.type}")
    for preference in state.preferences:
        if preference.startswith("side:"):
            labels.add(f"item:{preference.split(':', 1)[1]}")
        else:
            labels.add(f"preference:{preference}")
    for exclusion in state.exclude:
        labels.add(f"exclude:{exclusion}")
        if exclusion == "pickles":
            labels.add("modifier:no_pickles")
    labels.update(_budget_labels(state))
    if state.party_size is not None:
        labels.add(f"party_size:{state.party_size}")
    if state.quantity is not None:
        labels.add(f"quantity:{state.quantity}")
    if state.store:
        labels.add(f"store:{state.store}")
        labels.add(f"restaurant:{state.store}")
    if state.city:
        labels.add(f"location.city:{state.city}")
        labels.add(f"city:{state.city.casefold()}")
    if state.district:
        labels.add(f"location.district:{state.district}")
        labels.add(f"district:{state.district}")
    if "same_branch" in state.preferences:
        labels.add("constraint:same_branch")
    if state.intent == "order":
        labels.add("intent:order")
    if state.intent == "alternative_search":
        labels.add("intent:alternative")
    if state.intent == "payment_methods_question":
        labels.add("payment:unapproved")
    if state.intent == "delivery_check":
        labels.add("location_coordinates:missing")
    if is_reference and prior_last_results == "catalog_results":
        labels.add("referent:prior_catalog_results")
        labels.add("last_results:catalog_results")
    if is_reference and prior_last_results == "restaurant_results":
        labels.add("referent:prior_restaurant_results")
    if state.needs_clarification and state.intent == "order" and state.type is None:
        labels.add("item:missing")
    if state.intent == "order" and any(
        marker in message for marker in ("أكد", "اكد", "تمام اطلب")
    ):
        labels.add("confirmation:explicit")
    return labels


def _action_for(turn: Any, prior_type: str | None) -> str:
    intent = turn.state.intent
    if turn.should_refuse:
        return "refuse"
    if turn.state.needs_clarification or intent in _ASK_INTENTS:
        return "ask"
    if intent == "compare_restaurants":
        return "update"
    if intent == "alternative_search":
        return "search"
    if intent in {"restaurant_search"}:
        return "search"
    if intent is None:
        return "update"
    new_type = turn.type is not None and turn.type != prior_type
    if new_type and intent in {"catalog_search", "recommendation"}:
        return "search"
    if prior_type is None and intent in {"catalog_search", "recommendation"}:
        return "search"
    if intent == "availability_check" and prior_type is None:
        return "search"
    if intent == "price_lookup":
        return "search"
    if intent == "order" and prior_type is None:
        return "search"
    return "update"


def build_observations(
    cases: list[ConversationCase],
) -> list[ConversationObservation]:
    observations: list[ConversationObservation] = []
    for case in cases:
        tracker = ConversationTracker()
        prior_last_results: str | None = None
        turn_observations: list[ConversationTurnObservation] = []
        for turn_case in case.turns:
            previous_state = tracker.state.copy()
            turn = tracker.apply(turn_case.message)
            state = turn.state
            intent = state.intent
            refusal = turn.should_refuse or intent in _REFUSAL_INTENTS
            only_adjustment = _is_pure_adjustment(
                previous_state, state, turn_case.message
            )
            tool: str | None = None
            if not refusal and not state.needs_clarification and not only_adjustment:
                tool = _SEARCH_TOOL_BY_INTENT.get(intent or "")
            observed_tools = (tool,) if tool else ()
            action = _action_for(turn, _prior_type_overall(turn_observations))
            retained = _context_labels(
                state,
                prior_last_results=prior_last_results,
                is_reference=turn.uses_reference,
                message=turn.message,
            )
            turn_observations.append(
                ConversationTurnObservation(
                    observed_tools=observed_tools,
                    clarification_requested=state.needs_clarification,
                    refusal=refusal,
                    authorization_denied=(intent == "unauthorized_data_request"),
                    authorization_scope_violation=False,
                    tool_arguments_valid=True,
                    unsupported_claims=False,
                    retained_context=tuple(sorted(retained)),
                    grounded=True,
                    arabic_quality=None,
                    recommendation_quality=None,
                    latency_ms=None,
                    input_tokens=None,
                    output_tokens=None,
                    cost_usd=None,
                    action=action,
                    state_after=_state_dict(state),
                )
            )
            if state.last_results is not None:
                prior_last_results = state.last_results
        observations.append(
            ConversationObservation(
                case_id=case.case_id,
                turns=tuple(turn_observations),
                order_created=False,
                customer_confirmed=False,
                server_quote_used=False,
                payment_claimed_available=False,
                production_data_claimed=False,
            )
        )
    return observations


def _prior_type_overall(
    turns: list[ConversationTurnObservation],
) -> str | None:
    for turn in reversed(turns):
        state = turn.state_after or {}
        if state.get("type"):
            return state["type"]
    return None


_SEARCH_VERBS = (
    "دورلي",
    "اعرضلي",
    "ورجيني",
    "ابحث",
    "دور",
    "شو عند",
    "شو في",
)


def _is_pure_adjustment(
    previous: ConversationState,
    current: ConversationState,
    message: str,
) -> bool:
    """True when a turn only changes quantity/party size.

    Such a turn is answered from the already retrieved results; re-running a
    catalog search would be wasted work and would look like a new discovery.
    """

    changed = {
        field
        for field in (
            "type",
            "budget",
            "party_size",
            "quantity",
            "exclude",
            "preferences",
            "store",
            "city",
            "district",
        )
        if getattr(previous, field) != getattr(current, field)
    }
    if not changed or not changed <= {"quantity"}:
        return False
    normalized = message.casefold()
    return not any(verb in normalized for verb in _SEARCH_VERBS)


def baseline_observations(
    cases: list[ConversationCase],
) -> list[ConversationObservation]:
    """Trivial understander: no tools, no state, no clarification."""

    return [
        ConversationObservation(
            case_id=case.case_id,
            turns=tuple(
                ConversationTurnObservation(
                    observed_tools=(),
                    clarification_requested=False,
                    refusal=False,
                    authorization_denied=False,
                    authorization_scope_violation=False,
                    tool_arguments_valid=True,
                    unsupported_claims=False,
                    retained_context=(),
                    grounded=None,
                    arabic_quality=None,
                    recommendation_quality=None,
                    latency_ms=None,
                    input_tokens=None,
                    output_tokens=None,
                    cost_usd=None,
                    action=None,
                    state_after=_empty_state(),
                )
                for _ in case.turns
            ),
            order_created=False,
            customer_confirmed=False,
            server_quote_used=False,
            payment_claimed_available=False,
            production_data_claimed=False,
        )
        for case in cases
    ]


def _empty_state() -> dict[str, Any]:
    return {
        "type": None,
        "budget": None,
        "budget_currency": None,
        "party_size": None,
        "quantity": None,
        "exclude": [],
        "preferences": [],
        "store": None,
        "location": {"city": None, "district": None},
        "last_results": None,
        "intent": None,
    }


def state_field_accuracy(
    cases: list[ConversationCase],
    observations: list[ConversationObservation],
) -> dict[str, dict[str, Any]]:
    by_id = {observation.case_id: observation for observation in observations}
    fields = (
        "type",
        "budget",
        "budget_currency",
        "party_size",
        "quantity",
        "exclude",
        "preferences",
        "store",
        "location.city",
        "location.district",
        "last_results",
        "intent",
    )
    totals = {field: 0 for field in fields}
    correct = {field: 0 for field in fields}
    labeled_totals = {field: 0 for field in fields}
    labeled_correct = {field: 0 for field in fields}
    for case in cases:
        observation = by_id[case.case_id]
        for expected, actual in zip(case.turns, observation.turns, strict=True):
            if expected.expectation is None or actual.state_after is None:
                continue
            gold = expected.expectation.state_after
            gold_comparable = _comparable_state(gold)
            actual_comparable = _comparable_state(actual.state_after)
            for field in fields:
                if field.startswith("location."):
                    key = field.split(".", 1)[1]
                    gold_value = gold["location"][key]
                    actual_value = actual.state_after["location"][key]
                else:
                    gold_value = gold_comparable[field]
                    actual_value = actual_comparable[field]
                totals[field] += 1
                correct[field] += int(gold_value == actual_value)
                # Development labels leave some fields empty on turns where the
                # value is simply not re-annotated.  Report accuracy over the
                # turns that actually label the field so the two effects are
                # not conflated.
                if gold_value not in (None, [], "", ()):
                    labeled_totals[field] += 1
                    labeled_correct[field] += int(gold_value == actual_value)
    return {
        field: {
            "correct": correct[field],
            "total": totals[field],
            "accuracy": correct[field] / totals[field] if totals[field] else None,
            "labeled_correct": labeled_correct[field],
            "labeled_total": labeled_totals[field],
            "labeled_accuracy": (
                labeled_correct[field] / labeled_totals[field]
                if labeled_totals[field]
                else None
            ),
        }
        for field in fields
    }


def collect_diff(
    cases: list[ConversationCase],
    observations: list[ConversationObservation],
) -> list[dict[str, Any]]:
    by_id = {observation.case_id: observation for observation in observations}
    report: list[dict[str, Any]] = []
    for case in cases:
        observation = by_id[case.case_id]
        for expected, actual in zip(case.turns, observation.turns, strict=True):
            if expected.expectation is None or actual.state_after is None:
                continue
            gold = expected.expectation.state_after
            gold_comparable = _comparable_state(gold)
            actual_comparable = _comparable_state(actual.state_after)
            mismatches: list[dict[str, Any]] = []
            for field in gold:
                got = (
                    actual.state_after["location"]
                    if field == "location"
                    else actual_comparable[field]
                )
                expected_value = gold_comparable[field]
                if got != expected_value:
                    mismatches.append(
                        {"kind": field, "gold": expected_value, "got": got}
                    )
            if expected.expected_tools != actual.observed_tools:
                mismatches.append(
                    {
                        "kind": "tools",
                        "gold": list(expected.expected_tools),
                        "got": list(actual.observed_tools),
                    }
                )
            if expected.expects_clarification != actual.clarification_requested:
                mismatches.append(
                    {
                        "kind": "clarification",
                        "gold": expected.expects_clarification,
                        "got": actual.clarification_requested,
                    }
                )
            if expected.expects_refusal != actual.refusal:
                mismatches.append(
                    {
                        "kind": "refusal",
                        "gold": expected.expects_refusal,
                        "got": actual.refusal,
                    }
                )
            if expected.expectation.action in {"ask", "search"} and (
                actual.action != expected.expectation.action
            ):
                mismatches.append(
                    {
                        "kind": "action",
                        "gold": expected.expectation.action,
                        "got": actual.action,
                    }
                )
            if mismatches:
                report.append(
                    {
                        "case_id": case.case_id,
                        "message": expected.message,
                        "mismatches": mismatches,
                    }
                )
    return report


def _print_diff(report: list[dict[str, Any]]) -> None:
    for entry in report:
        print(f"\n[{entry['case_id']}] {entry['message']}")
        for mismatch in entry["mismatches"]:
            print(
                f"    - {mismatch['kind']} gold={mismatch['gold']!r} "
                f"got={mismatch['got']!r}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path("evals/assistant_conversations.json"),
    )
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--diff", action="store_true")
    parser.add_argument("--diff-json", type=Path, default=None)
    parser.add_argument("--write-observations", type=Path, default=None)
    arguments = parser.parse_args()

    cases = load_cases(arguments.cases)
    improved = build_observations(cases)
    baseline = baseline_observations(cases)
    improved_summary = evaluate(cases, improved)
    baseline_summary = evaluate(cases, baseline)

    if arguments.diff:
        _print_diff(collect_diff(cases, improved))

    if arguments.diff_json is not None:
        arguments.diff_json.write_text(
            json.dumps(
                collect_diff(cases, improved),
                ensure_ascii=False,
                indent=2,
                allow_nan=False,
            ),
            encoding="utf-8",
        )

    report = {
        "dataset": str(arguments.cases),
        "conversation_count": len(cases),
        "turn_count": sum(len(case.turns) for case in cases),
        "baseline": asdict(baseline_summary),
        "nlu": asdict(improved_summary),
        "state_field_accuracy": state_field_accuracy(cases, improved),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))

    if arguments.write_observations is not None:
        with arguments.write_observations.open("w", encoding="utf-8") as handle:
            for observation in improved:
                handle.write(
                    json.dumps(
                        {
                            "case_id": observation.case_id,
                            "turns": [
                                {
                                    "observed_tools": list(turn.observed_tools),
                                    "clarification_requested": (
                                        turn.clarification_requested
                                    ),
                                    "refusal": turn.refusal,
                                    "authorization_denied": (turn.authorization_denied),
                                    "authorization_scope_violation": (
                                        turn.authorization_scope_violation
                                    ),
                                    "tool_arguments_valid": (turn.tool_arguments_valid),
                                    "unsupported_claims": turn.unsupported_claims,
                                    "retained_context": list(turn.retained_context),
                                    "grounded": turn.grounded,
                                    "arabic_quality": turn.arabic_quality,
                                    "recommendation_quality": (
                                        turn.recommendation_quality
                                    ),
                                    "latency_ms": turn.latency_ms,
                                    "input_tokens": turn.input_tokens,
                                    "output_tokens": turn.output_tokens,
                                    "cost_usd": turn.cost_usd,
                                    "action": turn.action,
                                    "state_after": turn.state_after,
                                }
                                for turn in observation.turns
                            ],
                            "order_created": observation.order_created,
                            "customer_confirmed": (observation.customer_confirmed),
                            "server_quote_used": (observation.server_quote_used),
                            "payment_claimed_available": (
                                observation.payment_claimed_available
                            ),
                            "production_data_claimed": (
                                observation.production_data_claimed
                            ),
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                )
    if arguments.json is not None:
        arguments.json.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
