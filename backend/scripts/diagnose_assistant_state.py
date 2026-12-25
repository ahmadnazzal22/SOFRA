"""Diagnose deterministic assistant state mismatches turn by turn.

This is an audit tool, not an evaluator replacement. It preserves the original
corpus and prints/writes the exact fields that differ so a root cause can be
separated from an annotation or metric defect.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from app.services.assistant_conversation_evaluation import (
    _comparable_state,
    _labeled_state_fields,
    _state_field_value,
    labeled_state_accuracy,
    load_cases,
)
from scripts.evaluate_assistant_nlu import build_observations

STATE_FIELDS = (
    "type",
    "budget",
    "budget_currency",
    "party_size",
    "quantity",
    "exclude",
    "preferences",
    "store",
    "location",
    "last_results",
    "intent",
)


def _diff(expected: dict[str, Any], actual: dict[str, Any]) -> list[str]:
    expected = _comparable_state(expected)
    actual = _comparable_state(actual)
    return [field for field in STATE_FIELDS if expected.get(field) != actual.get(field)]


def diagnose(cases_path: Path) -> dict[str, Any]:
    cases = load_cases(cases_path)
    observations = {item.case_id: item for item in build_observations(cases)}
    field_mismatches: Counter[str] = Counter()
    field_totals: Counter[str] = Counter()
    labeled_field_mismatches: Counter[str] = Counter()
    labeled_field_totals: Counter[str] = Counter()
    case_mismatches: Counter[str] = Counter()
    category_totals: Counter[str] = Counter()
    category_mismatches: Counter[str] = Counter()
    labeled_category_totals: Counter[str] = Counter()
    labeled_category_mismatches: Counter[str] = Counter()
    length_totals: Counter[int] = Counter()
    length_mismatches: Counter[int] = Counter()
    labeled_length_totals: Counter[int] = Counter()
    labeled_length_mismatches: Counter[int] = Counter()
    failure_rows: list[dict[str, Any]] = []
    exact_turns = 0
    total_turns = 0
    labeled_failure_rows: list[dict[str, Any]] = []

    for case in cases:
        observation = observations[case.case_id]
        for index, (expected_turn, actual_turn) in enumerate(
            zip(case.turns, observation.turns, strict=True), start=1
        ):
            total_turns += 1
            expected = expected_turn.expectation.state_after
            actual = actual_turn.state_after or {}
            mismatched = _diff(expected, actual)
            for field in STATE_FIELDS:
                field_totals[field] += 1
            labeled = _labeled_state_fields(expected)
            actual_comparable = _comparable_state(actual)
            labeled_mismatched = [
                field
                for field, value in labeled.items()
                if _comparable_state({field: value})[field]
                != _comparable_state(
                    {field: _state_field_value(actual_comparable, field)}
                )[field]
            ]
            for field in labeled:
                labeled_field_totals[field] += 1
                if field in labeled_mismatched:
                    labeled_field_mismatches[field] += 1
            if labeled:
                labeled_length_totals[len(case.turns)] += 1
                for category in case.scenario_categories:
                    labeled_category_totals[category] += 1
                if labeled_mismatched:
                    labeled_length_mismatches[len(case.turns)] += 1
                    for category in case.scenario_categories:
                        labeled_category_mismatches[category] += 1
            if labeled and labeled_mismatched:
                labeled_failure_rows.append(
                    {
                        "case_id": case.case_id,
                        "turn": index,
                        "message": expected_turn.message,
                        "fields": labeled_mismatched,
                        "expected": {
                            field: labeled[field] for field in labeled_mismatched
                        },
                        "actual": {
                            field: _state_field_value(actual_comparable, field)
                            for field in labeled_mismatched
                        },
                    }
                )
            if mismatched:
                case_mismatches[case.case_id] += 1
                for category in case.scenario_categories:
                    category_mismatches[category] += 1
                length_mismatches[len(case.turns)] += 1
                for field in mismatched:
                    field_mismatches[field] += 1
                failure_rows.append(
                    {
                        "case_id": case.case_id,
                        "turn": index,
                        "message": expected_turn.message,
                        "categories": list(case.scenario_categories),
                        "expected": expected,
                        "actual": actual,
                        "fields": mismatched,
                    }
                )
            else:
                exact_turns += 1
            for category in case.scenario_categories:
                category_totals[category] += 1
            length_totals[len(case.turns)] += 1

    labeled_correct, labeled_total = labeled_state_accuracy(
        cases,
        list(observations.values()),
    )
    return {
        "dataset": str(cases_path),
        "cases": len(cases),
        "turns": total_turns,
        "exact_turns": exact_turns,
        "state_accuracy": exact_turns / total_turns if total_turns else None,
        "labeled_exact_turns": labeled_correct,
        "labeled_turns": labeled_total,
        "labeled_state_accuracy": (
            labeled_correct / labeled_total if labeled_total else None
        ),
        "field_totals": dict(field_totals),
        "field_mismatches": dict(field_mismatches),
        "field_accuracy": {
            field: 1 - (field_mismatches[field] / field_totals[field])
            for field in STATE_FIELDS
        },
        "labeled_field_totals": dict(labeled_field_totals),
        "labeled_field_mismatches": dict(labeled_field_mismatches),
        "labeled_field_accuracy": {
            field: 1
            - (labeled_field_mismatches[field] / labeled_field_totals[field])
            for field in STATE_FIELDS
            if labeled_field_totals[field]
        },
        "case_mismatches": dict(case_mismatches),
        "category_accuracy": {
            category: 1 - (category_mismatches[category] / total)
            for category, total in category_totals.items()
        },
        "length_accuracy": {
            str(length): 1 - (length_mismatches[length] / total)
            for length, total in length_totals.items()
        },
        "labeled_category_accuracy": {
            category: 1
            - (labeled_category_mismatches[category] / total)
            for category, total in labeled_category_totals.items()
        },
        "labeled_length_accuracy": {
            str(length): 1 - (labeled_length_mismatches[length] / total)
            for length, total in labeled_length_totals.items()
        },
        "failures": failure_rows,
        "labeled_failures": labeled_failure_rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path("evals/assistant_conversations.json"),
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = diagnose(args.cases)
    encoded = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                key: result[key]
                for key in (
                    "cases",
                    "turns",
                    "exact_turns",
                    "state_accuracy",
                    "labeled_exact_turns",
                    "labeled_turns",
                    "labeled_state_accuracy",
                    "field_mismatches",
                    "category_accuracy",
                    "length_accuracy",
                )
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
