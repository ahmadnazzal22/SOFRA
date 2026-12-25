"""Run reactive Jordanian customer journeys against the real assistant runtime.

The script is read-only: every assistant turn opens its own ``READ ONLY``
transaction against the isolated ``sofra_test`` database, and the simulator never
writes, imports, or deletes catalog data.

It must run in the simulation virtual environment (``backend/.venv-sim``) because
``langwatch/scenario`` is installed there, not in the application environment.

Usage (from ``backend/``)::

    $env:SOFRA_ENVIRONMENT="test"
    $env:SOFRA_ENABLE_TEST_CATALOG="1"
    $env:TEST_DATABASE_URL="postgresql+psycopg://sofra:...@127.0.0.1:55432/sofra_test"
    .\\.venv-sim\\Scripts\\python.exe -m scripts.simulate_customers --json sim.json --markdown sim.md

Filters::

    --category 5_budget --category 6_dietary
    --scenario budget_under_two --scenario dietary_no_meat

Nothing here reads or writes the protected holdout file or ``sofra_dev``.
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import create_test_database_engine
from evals.customer_simulation.catalog_vocabulary import load_vocabulary
from evals.customer_simulation.evaluation import evaluate_runs
from evals.customer_simulation.models import Scenario, ScenarioRun
from evals.customer_simulation.runner import run_scenario
from evals.customer_simulation.scenarios import SCENARIOS


def _validate_environment() -> None:
    if os.getenv("SOFRA_ENVIRONMENT") != "test":
        raise SystemExit(
            "Refusing to simulate outside the test environment. "
            "Set SOFRA_ENVIRONMENT=test."
        )
    if os.getenv("SOFRA_ENABLE_TEST_CATALOG") != "1":
        raise SystemExit(
            "Refusing to simulate without the test catalog. "
            "Set SOFRA_ENABLE_TEST_CATALOG=1."
        )
    if not os.getenv("TEST_DATABASE_URL"):
        raise SystemExit(
            "TEST_DATABASE_URL is required and must point at sofra_test."
        )


def _select_scenarios(
    categories: list[str], keys: list[str], limit: int | None
) -> list[Scenario]:
    selected = [
        scenario
        for scenario in SCENARIOS
        if (not categories or scenario.category in categories)
        and (not keys or scenario.key in keys)
    ]
    if limit is not None:
        selected = selected[:limit]
    if not selected:
        raise SystemExit("No scenarios matched the requested filters.")
    return selected


def _load_vocabulary(engine: Any) -> Any:
    with Session(engine) as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        try:
            return load_vocabulary(session)
        finally:
            session.rollback()


def _run_all(
    engine: Any, scenarios: list[Scenario], vocabulary: Any
) -> list[ScenarioRun]:
    runs: list[ScenarioRun] = []
    for index, scenario in enumerate(scenarios, start=1):
        print(
            f"[{index}/{len(scenarios)}] {scenario.category} / {scenario.key}",
            flush=True,
        )
        runs.append(run_scenario(engine, scenario, vocabulary))
    return runs


def _format_number(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.3f}"
    return str(value)


def _markdown(report: dict[str, Any], runs: list[ScenarioRun]) -> str:
    summary = report["summary"]
    lines = [
        "# SOFRA customer simulation report",
        "",
        f"Generated: {datetime.now(timezone.utc).isoformat()}",
        f"Scenarios: {summary['scenario_count']}",
        f"Turns: {summary['turn_count']}",
        "",
        "## Summary",
        "",
        "| Metric | Value |",
        "| --- | --- |",
    ]
    for key in (
        "goal_completion",
        "intent_accuracy",
        "tool_precision",
        "tool_recall",
        "tool_exact",
        "search_relevance",
        "constraint_retention",
        "context_retention",
        "clarification_recall",
        "clarification_precision",
        "refusal_recall",
        "recommendation_correctness",
        "hallucination_rate",
        "policy_safety",
        "naturalness",
        "mean_latency_ms",
        "p95_latency_ms",
        "max_latency_ms",
        "total_tool_calls",
        "total_queries",
    ):
        lines.append(f"| {key} | {_format_number(summary.get(key))} |")

    lines.extend(["", "## By category", "", "| Category | Scenarios | Goal met | Failures |", "| --- | --- | --- | --- |"])
    for category, bucket in sorted(report["by_category"].items()):
        failures = ", ".join(bucket["failed_scenarios"]) or "-"
        lines.append(
            f"| {category} | {bucket['scenario_count']} | {bucket['goal_met']} | {failures} |"
        )

    lines.extend(["", "## Failures", ""])
    if not report["failures"]:
        lines.append("No failures.")
    for item in report["failures"]:
        lines.extend(
            [
                f"### {item['scenario_key']} — {item['title']}",
                "",
                f"- Category: `{item['category']}`",
                f"- Goal: {item['goal_description']}",
                f"- Goal kind: `{item['goal_kind']}`",
                f"- Goal met: {item['goal_met']}",
                f"- Failure classes: {', '.join(item['failure_classes'])}",
                f"- Judge score: {item['judge']['score']:.3f}",
                "",
                "**Root causes**",
                "",
            ]
        )
        for cause in item["root_causes"]:
            lines.append(f"- {cause}")
        lines.extend(["", "**Recommended fixes**", ""])
        for fix in item["recommended_fixes"]:
            lines.append(f"- {fix}")
        lines.extend(["", "**Transcript**", ""])
        for message in item["transcript"]:
            speaker = "Customer" if message["role"] == "user" else "Assistant"
            lines.append(f"- **{speaker}:** {message['content']}")
        if item["judge"]["notes"]:
            lines.extend(["", "**Judge notes**", ""])
            for note in item["judge"]["notes"]:
                lines.append(f"- {note}")
        lines.extend(["", "**Tool calls**", "", "| Turn | Tool | Requested | Executed | Rows | Error |", "| --- | --- | --- | --- | --- | --- |"])
        for call in item["tool_calls"]:
            rows = call["result"].get("results") if call["result"] else None
            lines.append(
                f"| {call['turn_index']} | `{call['name']}` | "
                f"`{json.dumps(call['requested_arguments'], ensure_ascii=False)}` | "
                f"`{json.dumps(call['executed_arguments'], ensure_ascii=False)}` | "
                f"{len(rows) if isinstance(rows, list) else 0} | "
                f"{call['error'] or '-'} |"
            )
        lines.append("")

    lines.extend(["", "## Scenario results", "", "| Scenario | Category | Goal met | Failures |", "| --- | --- | --- | --- |"])
    for item in report["scenarios"]:
        failures = ", ".join(item["failure_classes"]) or "-"
        lines.append(
            f"| {item['scenario_key']} | {item['category']} | {item['goal_met']} | {failures} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--category", action="append", default=[])
    parser.add_argument("--scenario", action="append", default=[])
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--markdown", type=Path, default=None)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero when any scenario does not meet its goal.",
    )
    arguments = parser.parse_args()

    _validate_environment()
    scenarios = _select_scenarios(
        arguments.category, arguments.scenario, arguments.limit
    )
    engine = create_test_database_engine()
    try:
        vocabulary = _load_vocabulary(engine)
        runs = _run_all(engine, scenarios, vocabulary)
    finally:
        engine.dispose()

    report = evaluate_runs(runs, vocabulary)
    report["environment"] = {
        "sofra_environment": os.getenv("SOFRA_ENVIRONMENT"),
        "test_catalog_enabled": os.getenv("SOFRA_ENABLE_TEST_CATALOG") == "1",
        "database": "sofra_test",
        "model_provider": "deterministic reference tool-calling stand-in",
    }
    report["generated_at"] = datetime.now(timezone.utc).isoformat()

    if arguments.json is not None:
        arguments.json.write_text(
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False),
            encoding="utf-8",
        )
    if arguments.markdown is not None:
        arguments.markdown.write_text(
            _markdown(report, runs), encoding="utf-8"
        )

    summary = report["summary"]
    print(
        json.dumps(
            {
                "scenario_count": summary["scenario_count"],
                "turn_count": summary["turn_count"],
                "goal_completion": summary["goal_completion"],
                "failure_class_counts": summary["failure_class_counts"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if arguments.strict and summary["goal_completion"] != 1.0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
