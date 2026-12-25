"""Recompute derived evidence from the completed run's raw JSON report.

No tests are executed here. This exists because Playwright's JSON reporter uses
``expected``/``unexpected`` status labels; the first orchestrator aggregation
counted them as ``other``. The raw report is the source of truth.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODULE_PATH = ROOT / "run_all_skipped_e2e.py"
SPEC = importlib.util.spec_from_file_location("all_skipped_orchestrator", MODULE_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load the orchestrator module")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

RESULTS_PATH = ROOT / "ALL_SKIPPED_E2E_RESULTS.json"
SUMMARY_PATH = ROOT / "ALL_SKIPPED_E2E_RUN.md"
RAW_REPORT = ROOT / "all-skipped-A-playwright.json"

BLOCKERS = {
    (
        "customer-order-lifecycle.spec.ts",
        "timeline shows the backend actor and accepted orders request cancellation",
    ): (
        "expect(getByRole('log').locator('article')).toHaveCount(3) timed out "
        "after 10s; 0 articles were present when the assertion settled "
        "(trackOrder line 80)."
    ),
    (
        "customer-order-lifecycle.spec.ts",
        "pending orders cancel directly and report the returned status",
    ): (
        "expect(getByRole('log').locator('article')).toHaveCount(3) timed out "
        "after 10s; the log went from 2 articles to 0 instead of 3 "
        "(trackOrder line 80)."
    ),
    (
        "mfa-expiry.spec.ts",
        "countdown expires, blocks submission, and returns to login",
    ): (
        "expect(getByRole('alert')).toContainText(...) hit a strict-mode "
        "violation: 2 role=alert elements matched (#auth-error and Next's "
        "#__next-route-announcer__) at line 39."
    ),
    (
        "mfa-expiry.spec.ts",
        "backend MFA failure is localized instead of leaking English text",
    ): (
        "expect(getByRole('alert')).toContainText(...) hit a strict-mode "
        "violation: 2 role=alert elements matched (#auth-error and Next's "
        "#__next-route-announcer__) at line 84."
    ),
}


def main() -> int:
    result = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    report = json.loads(RAW_REPORT.read_text(encoding="utf-8"))
    counts, records = MODULE.summarize_report(report)
    zero = {"discovered": 0, "passed": 0, "failed": 0, "skipped": 0, "other": 0}
    statuses = {(record["file"], record["title"]): record["status"] for record in records}

    failed = [
        {
            "file": record["file"],
            "title": record["title"],
            "blocker": BLOCKERS.get(
                (record["file"], record["title"]), "assertion failed"
            ),
        }
        for record in records
        if record["status"] == "failed"
    ]
    unverified = sorted(
        f"{file} :: {title} ({statuses.get((file, title), 'not executed')})"
        for file, title in MODULE.ALL_BASELINE_SKIPS
        if statuses.get((file, title)) != "passed"
    )
    totals = {
        "discovered": counts["discovered"],
        "passed": counts["passed"],
        "failed": counts["failed"],
        "skipped": counts["skipped"],
        "executed": counts["discovered"] - counts["skipped"],
    }

    result.update(
        result="FAIL",
        phases={"A": counts, "B": zero, "C": zero},
        totals=totals,
        verified_baseline_skips_passed=len(MODULE.ALL_BASELINE_SKIPS) - len(unverified),
        unverified_baseline_skips=unverified,
        failed_tests=failed,
        blockers=[
            "phase A failed: exit=1, failed=4, skipped=0",
            "Phase B and Phase C were not launched because Phase A failed.",
            *[f"{item['file']} :: {item['title']}" for item in failed],
        ],
        error="phase A failed: exit=1, failed=4, skipped=0",
        linked_order_id="not run",
        linked_detail="not run",
        aggregation_note=(
            "Derived counts recomputed from the raw JSON reporter output after "
            "the completed run (expected=passed, unexpected=failed); no tests "
            "were rerun."
        ),
    )
    RESULTS_PATH.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    SUMMARY_PATH.write_text(MODULE.markdown_evidence(result), encoding="utf-8")
    print(f"BASELINE_SKIPS={len(MODULE.ALL_BASELINE_SKIPS)}")
    print(f"VERIFIED_PASSED={result['verified_baseline_skips_passed']}")
    print(f"UNVERIFIED={len(unverified)}")
    print(f"TOTALS={totals}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
