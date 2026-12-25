"""Evaluate a real remote assistant model against the SOFRA evaluation corpora.

Labels are read from the repository corpus and never modified.

This script can run:
  - first-turn-only probes (legacy/quota-constrained mode, default), or
  - full multi-turn conversations per case with preserved conversation history.

It is designed for quota-aware, reproducible evidence collection:
  - configurable inter-request interval,
  - adaptive backoff on rate-limit/quota errors (honors Retry-After when the
    provider surfaces it in the error text, with bounded exponential fallback),
  - optional checkpoint/resume so a long batch can be continued without
    re-running completed cases,
  - exact per-case/per-turn outcome recording (success, rate-limited, transient,
    provider/model error, infrastructure error) without silently omitting cases.

The deterministic NLU baseline for the same corpus is computed with
``scripts.evaluate_assistant_nlu.build_observations`` for tool-selection context.

Usage (from ``backend/``)::

    TEST_DATABASE_URL=... SOFRA_TESTING=1 \
    SOFRA_ASSISTANT_PROVIDER=openai-compatible \
    SOFRA_ASSISTANT_FREE_ONLY=true SOFRA_ASSISTANT_ANONYMOUS_FREE=true \
    SOFRA_ASSISTANT_MODEL=openai-fast \
    SOFRA_ASSISTANT_BASE_URL=https://text.pollinations.ai/openai \
    python scripts/evaluate_remote_model.py \
      --cases evals/assistant_conversations_extended.json \
      --all-turns --interval 46 --output ../docs/ai-assistant/evidence/run.json
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI  # noqa: E402
from pydantic_ai import capture_run_messages  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db.session import create_test_database_engine  # noqa: E402
from app.services.assistant_conversation_evaluation import load_cases  # noqa: E402
from app.services.assistant_errors import (  # noqa: E402
    AssistantProviderError,
    AssistantProviderRateLimited,
    AssistantProviderTransientError,
)
from app.services.assistant_provider import configure_assistant_model_adapter  # noqa: E402
from app.services.assistant_runtime import AssistantModelContext  # noqa: E402
from scripts.evaluate_assistant_nlu import build_observations  # noqa: E402


def _usage_totals(messages: list[Any]) -> tuple[int, int]:
    """Sum input/output tokens across every model response in one turn."""
    input_tokens = 0
    output_tokens = 0
    for message in messages:
        usage = getattr(message, "usage", None)
        if usage is None:
            continue
        input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens += int(getattr(usage, "output_tokens", 0) or 0)
    return input_tokens, output_tokens


def _emitted_tools(messages: list[Any]) -> list[str]:
    names: list[str] = []
    for message in messages:
        for part in getattr(message, "parts", ()):
            if type(part).__name__ == "ToolCallPart":
                names.append(part.tool_name)
    return names


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return round(ordered[index], 1)


def _retry_after_seconds(error: Exception) -> float | None:
    text = str(error)
    for pattern in (
        r"retry[- ]after[:= ]+(\d+(?:\.\d+)?)",
        r"(\d+(?:\.\d+)?)\s*s(?:ec(?:onds?)?)?\b",
        r"wait\s+(\d+(?:\.\d+)?)",
    ):
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            try:
                value = float(match.group(1))
                if 0 < value <= 3600:
                    return value
            except ValueError:
                pass
    return None


def _classify_failure(error: Exception) -> tuple[str, str]:
    name = type(error).__name__
    if isinstance(error, AssistantProviderRateLimited):
        return name, "provider_quota"
    if isinstance(error, AssistantProviderTransientError):
        return name, "provider_transient"
    if isinstance(error, AssistantProviderError):
        return name, "provider_or_model"
    if isinstance(error, (ConnectionError, TimeoutError, OSError)):
        return name, "infrastructure"
    return name, "provider_or_model"


def _score(expected: tuple[str, ...], observed: list[str]) -> dict[str, Any]:
    expected_set, observed_set = set(expected), set(observed)
    hits = len(expected_set & observed_set)
    precision = round(hits / len(observed_set), 4) if observed_set else None
    recall = round(hits / len(expected_set), 4) if expected_set else None
    return {
        "expected": list(expected),
        "observed": observed,
        "exact": list(expected) == observed,
        "precision": precision,
        "recall": recall,
    }


def _aggregate(scores: list[dict[str, Any]]) -> dict[str, Any]:
    precisions = [s["precision"] for s in scores if s.get("precision") is not None]
    recalls = [s["recall"] for s in scores if s.get("recall") is not None]
    return {
        "exact_tool_set_matches": sum(1 for s in scores if s.get("exact")),
        "cases_or_turns": len(scores),
        "mean_precision": (
            round(statistics.fmean(precisions), 4) if precisions else None
        ),
        "mean_recall": round(statistics.fmean(recalls), 4) if recalls else None,
    }


def _load_checkpoint(path: Path | None) -> dict[str, Any]:
    if not path or not path.exists():
        return {"completed_case_ids": [], "results": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("completed_case_ids", [])
            data.setdefault("results", [])
            return data
    except Exception:
        pass
    return {"completed_case_ids": [], "results": []}


def _save_checkpoint(path: Path | None, payload: dict[str, Any]) -> None:
    if not path:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cases", default="evals/assistant_conversations_extended.json"
    )
    parser.add_argument("--limit", type=int, default=0, help="0 means all cases")
    parser.add_argument("--start", type=int, default=0, help="0-based case offset")
    parser.add_argument("--interval", type=float, default=46.0)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--max-backoff", type=float, default=120.0)
    parser.add_argument("--all-turns", action="store_true")
    parser.add_argument(
        "--longest-first",
        action="store_true",
        help=(
            "Evaluate the longest conversations first so multi-turn evidence is "
            "captured before a quota-limited run is interrupted."
        ),
    )
    parser.add_argument("--checkpoint", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    all_cases = load_cases(Path(args.cases))
    if args.longest_first:
        all_cases = sorted(all_cases, key=lambda case: -len(case.turns))
    if args.start:
        all_cases = all_cases[args.start :]
    if args.limit and args.limit > 0:
        all_cases = all_cases[: args.limit]

    deterministic = {
        obs.case_id: obs for obs in build_observations(load_cases(Path(args.cases)))
    }

    checkpoint_path = Path(args.checkpoint) if args.checkpoint else None
    checkpoint = _load_checkpoint(checkpoint_path)
    completed_ids = set(checkpoint.get("completed_case_ids") or [])
    results: list[dict[str, Any]] = list(checkpoint.get("results") or [])

    app = FastAPI()
    configure_assistant_model_adapter(app)
    adapter = getattr(app.state, "assistant_model_adapter", None)
    if adapter is None:
        print("No remote assistant provider configured.", file=sys.stderr)
        return 2

    engine = create_test_database_engine()
    last_request = 0.0
    try:
        with engine.connect() as connection:
            db_name = connection.scalar(text("SELECT current_database()"))
            if db_name != "sofra_test":
                print(
                    f"Refusing to run outside sofra_test (got {db_name!r}).",
                    file=sys.stderr,
                )
                return 3
            session = Session(bind=connection)
            customer = SimpleNamespace(id=uuid.uuid4(), global_role=None)
            for case in all_cases:
                if case.case_id in completed_ids:
                    continue
                turns = list(case.turns) if args.all_turns else [case.turns[0]]
                history: list[dict[str, Any]] = []
                turn_results: list[dict[str, Any]] = []
                case_ok = True
                baseline_obs = deterministic.get(case.case_id)
                for index, turn in enumerate(turns):
                    expected = tuple(turn.expected_tools)
                    history.append({"role": "user", "content": turn.message})
                    attempt = 0
                    while True:
                        wait = args.interval - (time.monotonic() - last_request)
                        if wait > 0:
                            time.sleep(wait)
                        context = AssistantModelContext(
                            session=session,
                            user=customer,
                            trace_id=f"eval-{case.case_id[:12]}-{index}-{attempt}",
                        )
                        started = time.perf_counter()
                        error_name = None
                        failure_category = None
                        answer = ""
                        emitted: list[str] = []
                        messages: list[Any] = []
                        try:
                            with capture_run_messages() as messages:
                                assistant_turn = adapter.complete(
                                    list(history),
                                    [],
                                    context=context,
                                )
                            answer = assistant_turn.text or ""
                            emitted = _emitted_tools(messages) or list(
                                getattr(assistant_turn, "tools_used", ()) or ()
                            )
                            input_tokens, output_tokens = _usage_totals(messages)
                        except Exception as error:  # recorded, never masked
                            error_name, failure_category = _classify_failure(error)
                            retry_after = _retry_after_seconds(error)
                            last_request = time.monotonic()
                            latency_ms = round(
                                (time.perf_counter() - started) * 1000, 1
                            )
                            if (
                                failure_category
                                in {"provider_quota", "provider_transient"}
                                and attempt < args.max_retries
                            ):
                                attempt += 1
                                backoff = retry_after or min(
                                    args.max_backoff,
                                    max(args.interval, 5.0) * (2 ** (attempt - 1)),
                                )
                                time.sleep(min(backoff, args.max_backoff))
                                continue
                            turn_results.append(
                                {
                                    "turn_index": index,
                                    "message": turn.message,
                                    "model": _score(expected, emitted),
                                    "ok": False,
                                    "error": error_name,
                                    "failure_category": failure_category,
                                    "attempts": attempt + 1,
                                    "latency_ms": latency_ms,
                                    "answer": "",
                                }
                            )
                            case_ok = False
                            print(
                                f"[{case.case_id}#{index}] FAILED "
                                f"{error_name} ({failure_category}) "
                                f"attempts={attempt + 1}",
                                flush=True,
                            )
                            history.append({"role": "assistant", "content": ""})
                            break
                        else:
                            last_request = time.monotonic()
                            latency_ms = round(
                                (time.perf_counter() - started) * 1000, 1
                            )
                            baseline_turn = None
                            if baseline_obs and index < len(baseline_obs.turns):
                                baseline_turn = baseline_obs.turns[index]
                            turn_results.append(
                                {
                                    "turn_index": index,
                                    "message": turn.message,
                                    "model": _score(expected, emitted),
                                    "baseline": (
                                        _score(
                                            tuple(turn.expected_tools),
                                            list(
                                                getattr(
                                                    baseline_turn,
                                                    "observed_tools",
                                                    (),
                                                )
                                                or ()
                                            ),
                                        )
                                        if baseline_turn
                                        else None
                                    ),
                                    "ok": True,
                                    "error": None,
                                    "failure_category": None,
                                    "attempts": attempt + 1,
                                    "latency_ms": latency_ms,
                                    "input_tokens": input_tokens,
                                    "output_tokens": output_tokens,
                                    "answer": answer[:400],
                                }
                            )
                            history.append({"role": "assistant", "content": answer})
                            print(
                                f"[{case.case_id}#{index}] ok tools={emitted} "
                                f"exact={turn_results[-1]['model']['exact']} "
                                f"latency_ms={latency_ms} tokens="
                                f"{input_tokens}/{output_tokens}",
                                flush=True,
                            )
                            break

                case_result = {
                    "case_id": case.case_id,
                    "turn_count": len(turns),
                    "ok": case_ok and all(t["ok"] for t in turn_results),
                    "completed_turns": sum(1 for t in turn_results if t["ok"]),
                    "turns": turn_results,
                }
                results.append(case_result)
                completed_ids.add(case.case_id)
                checkpoint["completed_case_ids"] = sorted(completed_ids)
                checkpoint["results"] = results
                _save_checkpoint(checkpoint_path, checkpoint)
    finally:
        engine.dispose()

    all_turn_scores = [t["model"] for r in results for t in r["turns"]]
    all_baseline_scores = [
        t["baseline"] for r in results for t in r["turns"] if t.get("baseline")
    ]
    latencies = [t["latency_ms"] for r in results for t in r["turns"] if t.get("ok")]
    failures = [t for r in results for t in r["turns"] if t.get("error")]
    failure_categories = sorted(
        {t["failure_category"] for t in failures if t.get("failure_category")}
    )
    summary = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "provider": getattr(adapter, "provider_name", None),
        "model": getattr(adapter, "model_name", None),
        "corpus": args.cases,
        "all_turns": bool(args.all_turns),
        "cases_evaluated": len(results),
        "cases_fully_completed": sum(1 for r in results if r["ok"]),
        "turns_evaluated": sum(len(r["turns"]) for r in results),
        "turns_completed": sum(r["completed_turns"] for r in results),
        "model_tool_selection": _aggregate(all_turn_scores),
        "deterministic_baseline_tool_selection": (
            _aggregate(all_baseline_scores) if all_baseline_scores else None
        ),
        "model_turn_success_rate": round(
            sum(r["completed_turns"] for r in results)
            / max(1, sum(len(r["turns"]) for r in results)),
            4,
        ),
        "model_case_success_rate": round(
            sum(1 for r in results if r["ok"]) / max(1, len(results)), 4
        ),
        "latency_ms": {
            "median": round(statistics.median(latencies), 1) if latencies else None,
            "p95": _percentile(latencies, 0.95),
            "samples": len(latencies),
        },
        "input_tokens": sum(
            t.get("input_tokens", 0) for r in results for t in r["turns"]
        ),
        "output_tokens": sum(
            t.get("output_tokens", 0) for r in results for t in r["turns"]
        ),
        "failure_count": len(failures),
        "failure_categories": failure_categories,
        "failures": sorted({t["error"] for t in failures}),
        "label_changes": "none",
    }
    output = {"summary": summary, "results": results}
    rendered = json.dumps(output, ensure_ascii=False, indent=2)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
