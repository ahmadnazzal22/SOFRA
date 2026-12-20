"""Validate the SOFRA alerting package without any monitoring account.

Checks performed here (all offline):
  * the rules file parses and every rule has alert/expr/for/severity/runbook;
  * every ``runbook:`` label points at a real heading in RUNBOOK.md;
  * every alert is covered by at least one case in the promtool test file;
  * promtool is executed when it is installed (rule syntax + unit tests).

Usage:
    python infrastructure/monitoring/verify_alert_rules.py
    python infrastructure/monitoring/verify_alert_rules.py --no-promtool
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
DEFAULT_RULES = HERE / "alerts" / "sofra.rules.yml"
DEFAULT_TESTS = HERE / "tests" / "sofra.rules.test.yml"
DEFAULT_RUNBOOK = HERE / "RUNBOOK.md"
ALLOWED_SEVERITIES = {"critical", "warning", "info"}


def _slug(heading: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", heading.lower())


def validate(rules_path: Path, tests_path: Path, runbook_path: Path) -> list[str]:
    problems: list[str] = []
    rules_doc = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
    groups = rules_doc.get("groups") if isinstance(rules_doc, dict) else None
    if not isinstance(groups, list) or not groups:
        return [f"{rules_path}: no rule groups found"]

    alerts: dict[str, dict] = {}
    for group in groups:
        for rule in group.get("rules", []):
            name = rule.get("alert")
            if not name:
                continue
            alerts[name] = rule
            for key in ("expr", "for"):
                if not rule.get(key):
                    problems.append(f"{name}: missing '{key}'")
            labels = rule.get("labels") or {}
            severity = labels.get("severity")
            if severity not in ALLOWED_SEVERITIES:
                problems.append(f"{name}: severity '{severity}' is not {sorted(ALLOWED_SEVERITIES)}")
            anchor = labels.get("runbook")
            if not anchor:
                problems.append(f"{name}: missing runbook label")
            annotations = rule.get("annotations") or {}
            if not annotations.get("summary"):
                problems.append(f"{name}: missing annotations.summary")
            expected_url = f"infrastructure/monitoring/RUNBOOK.md#{anchor}"
            if annotations.get("runbook_url") != expected_url:
                problems.append(
                    f"{name}: runbook_url must be '{expected_url}'"
                )

    headings = {
        _slug(match.group(1).strip())
        for match in re.finditer(
            r"^#+\s+(.+)$", runbook_path.read_text(encoding="utf-8"), re.M
        )
    }
    for name, rule in alerts.items():
        anchor = (rule.get("labels") or {}).get("runbook")
        if anchor and anchor.lower() not in headings:
            problems.append(f"{name}: RUNBOOK.md has no section for '{anchor}'")

    tests_doc = yaml.safe_load(tests_path.read_text(encoding="utf-8"))
    tested = set()
    for case in tests_doc.get("tests", []):
        for assertion in case.get("alert_rule_test", []):
            name = assertion.get("alertname")
            if name not in alerts:
                problems.append(f"test references unknown alert '{name}'")
            tested.add(name)
    untested = sorted(set(alerts) - tested)
    if untested:
        problems.append(f"alerts without any promtool test case: {', '.join(untested)}")

    declared = tests_doc.get("rule_files") or []
    for entry in declared:
        resolved = (tests_path.parent / entry).resolve()
        if resolved != rules_path.resolve():
            problems.append(f"test rule_files '{entry}' does not resolve to {rules_path.name}")

    return problems


def run_promtool(rules_path: Path, tests_path: Path) -> list[str]:
    promtool = shutil.which("promtool")
    if promtool is None:
        print("promtool not found on PATH: skipping Prometheus's own parser.")
        return []
    problems: list[str] = []
    for command in (
        [promtool, "check", "rules", str(rules_path)],
        [promtool, "test", "rules", str(tests_path)],
    ):
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
        label = " ".join(command[1:3])
        if completed.returncode != 0:
            problems.append(f"promtool {label} failed:\n{completed.stdout}{completed.stderr}")
        else:
            print(f"promtool {label}: ok")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate SOFRA alert rules offline.")
    parser.add_argument("--rules", type=Path, default=DEFAULT_RULES)
    parser.add_argument("--tests", type=Path, default=DEFAULT_TESTS)
    parser.add_argument("--runbook", type=Path, default=DEFAULT_RUNBOOK)
    parser.add_argument("--no-promtool", action="store_true")
    args = parser.parse_args(argv)

    problems = validate(args.rules, args.tests, args.runbook)
    if not args.no_promtool:
        problems += run_promtool(args.rules, args.tests)

    if problems:
        print(f"{len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print("alert rules, runbook links and test coverage: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
