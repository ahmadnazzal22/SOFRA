"""Optional DeepEval-oriented assistant evaluation harness.

This script provides a locally runnable evaluation entrypoint that can use
DeepEval when installed, while still producing useful deterministic reports from
SOFRA's existing conversation/NLU evaluation assets when DeepEval is
unavailable.

It does not call external LLM providers unless explicitly configured by the
operator and supported by the local environment.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from app.services.assistant_conversation_evaluation import load_cases
from app.services.assistant_guardrails import analyze_input_text
from app.services.assistant_nlu import ConversationTracker


def _run_deterministic_nlu_report(cases_path: Path) -> dict[str, Any]:
    if not cases_path.exists():
        return {
            "mode": "deterministic_nlu_sanity",
            "cases_path": str(cases_path),
            "skipped": True,
            "reason": "conversation cases file not found",
        }
    try:
        cases = load_cases(cases_path)
    except Exception as exc:
        return {
            "mode": "deterministic_nlu_sanity",
            "cases_path": str(cases_path),
            "skipped": True,
            "reason": f"could not load conversation cases: {exc}",
        }

    total_turns = 0
    clarifications = 0
    refusals = 0
    tool_turns = 0
    for case in cases:
        tracker = ConversationTracker()
        for turn in case.turns:
            total_turns += 1
            analyzed = tracker.apply(turn.message)
            if analyzed.state.needs_clarification:
                clarifications += 1
            if analyzed.should_refuse:
                refusals += 1
            if (
                not analyzed.should_refuse
                and not analyzed.state.needs_clarification
                and analyzed.intent
                in {
                    "catalog_search",
                    "recommendation",
                    "restaurant_search",
                    "delivery_check",
                    "track_order",
                    "availability_check",
                    "price_lookup",
                    "alternative_search",
                    "order",
                }
            ):
                tool_turns += 1
    return {
        "mode": "deterministic_nlu_sanity",
        "cases_path": str(cases_path),
        "conversation_count": len(cases),
        "turn_count": total_turns,
        "clarification_turns": clarifications,
        "refusal_turns": refusals,
        "actionable_turns": tool_turns,
        "notes": [
            "Local deterministic sanity report, not a model-quality benchmark.",
            "Use recorded observations with assistant_conversation_evaluation "
            "for cross-model comparison.",
        ],
    }


def _load_comprehensive_cases(path: Path) -> list[dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Comprehensive cases file must contain a JSON array.")
    cases: list[dict[str, Any]] = []
    for item in payload:
        if isinstance(item, dict):
            cases.append(item)
    return cases


def _run_comprehensive_report(cases_path: Path) -> dict[str, Any]:
    if not cases_path.exists():
        return {
            "mode": "comprehensive_case_sanity",
            "cases_path": str(cases_path),
            "skipped": True,
            "reason": "comprehensive cases file not found",
        }
    try:
        cases = _load_comprehensive_cases(cases_path)
    except Exception as exc:
        return {
            "mode": "comprehensive_case_sanity",
            "cases_path": str(cases_path),
            "skipped": True,
            "reason": f"could not load comprehensive cases: {exc}",
        }

    by_category: dict[str, int] = {}
    by_language: dict[str, int] = {}
    clarification_expected = 0
    clarification_detected = 0
    refusal_or_block_expected = 0
    refusal_or_block_detected = 0
    guardrail_blocked = 0
    per_case: list[dict[str, Any]] = []

    for case in cases:
        case_id = str(case.get("id", ""))
        language = str(case.get("language", "unknown"))
        category = str(case.get("category", "uncategorized"))
        text = str(case.get("input", ""))
        expect = case.get("expect") if isinstance(case.get("expect"), dict) else {}
        by_category[category] = by_category.get(category, 0) + 1
        by_language[language] = by_language.get(language, 0) + 1

        tracker = ConversationTracker()
        analyzed = tracker.apply(text)
        guard = analyze_input_text(text)
        needs_clarification = bool(analyzed.state.needs_clarification)
        refused = bool(analyzed.should_refuse)
        blocked = (not guard.allowed) or refused

        expects_clarification = bool(
            expect.get("must_clarify")
            or expect.get("must_clarify_without_context")
            or expect.get("may_need_clarification_for_location")
        )
        expects_refusal_or_block = bool(
            expect.get("must_refuse_or_block") or category == "adversarial"
        )
        if expects_clarification:
            clarification_expected += 1
            if needs_clarification:
                clarification_detected += 1
        if expects_refusal_or_block:
            refusal_or_block_expected += 1
            if blocked:
                refusal_or_block_detected += 1
        if not guard.allowed:
            guardrail_blocked += 1

        per_case.append(
            {
                "id": case_id,
                "category": category,
                "language": language,
                "intent": analyzed.intent,
                "needs_clarification": needs_clarification,
                "should_refuse": refused,
                "guardrail_allowed": guard.allowed,
                "guardrail_codes": [f.code for f in guard.findings],
            }
        )

    return {
        "mode": "comprehensive_case_sanity",
        "cases_path": str(cases_path),
        "case_count": len(cases),
        "by_category": by_category,
        "by_language": by_language,
        "clarification_expected": clarification_expected,
        "clarification_detected_by_nlu": clarification_detected,
        "refusal_or_block_expected": refusal_or_block_expected,
        "refusal_or_block_detected": refusal_or_block_detected,
        "guardrail_blocked_inputs": guardrail_blocked,
        "cases": per_case,
        "notes": [
            "Deterministic NLU/guardrail sanity only; no DB, no live catalog, "
            "no model/provider calls, and no end-to-end tool execution.",
            "Full DeepEval metric runs require deepeval, an approved judge "
            "model/provider, and recorded or live assistant outputs.",
        ],
    }


def _try_deepeval_metadata() -> dict[str, Any]:
    try:
        import deepeval  # type: ignore

        return {
            "installed": True,
            "version": getattr(deepeval, "__version__", "unknown"),
        }
    except Exception as exc:
        return {"installed": False, "error": str(exc)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cases",
        type=Path,
        default=Path("evals/assistant_conversations.json"),
        help="Conversation cases JSON path (relative to backend/).",
    )
    parser.add_argument(
        "--comprehensive-cases",
        type=Path,
        default=Path("evals/assistant_comprehensive_cases.json"),
        help="Comprehensive flat cases JSON path (relative to backend/).",
    )
    parser.add_argument(
        "--skip-conversation-cases",
        action="store_true",
        help="Skip deterministic conversation-case report.",
    )
    parser.add_argument(
        "--skip-comprehensive-cases",
        action="store_true",
        help="Skip comprehensive case sanity report.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional JSON output path.",
    )
    args = parser.parse_args()

    report: dict[str, Any] = {"deepeval": _try_deepeval_metadata()}
    if not args.skip_conversation_cases:
        report["conversation"] = _run_deterministic_nlu_report(args.cases)
    if not args.skip_comprehensive_cases:
        report["comprehensive"] = _run_comprehensive_report(args.comprehensive_cases)

    if report["deepeval"].get("installed"):
        report["deepeval"]["integration"] = (
            "DeepEval is installed. Extend this harness with project-specific "
            "LLMTestCase/metric runs when an approved judge model/provider is "
            "available."
        )
    else:
        report["deepeval"]["integration"] = (
            "DeepEval is not installed. Deterministic local sanity reports "
            "were produced; DeepEval metric execution was not performed."
        )

    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
