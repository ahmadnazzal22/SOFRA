"""Guardrails for the read-only readiness probe."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "refund_readiness_check.py"


def _run(
    *args: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )


def test_probe_refuses_a_shared_database() -> None:
    completed = _run(
        "--database-url",
        "postgresql+psycopg://user@127.0.0.1:5432/sofra_dev",
        "--confirm-database",
        "sofra_dev",
    )
    assert completed.returncode == 2
    assert "Refusing to run" in completed.stderr


def test_probe_requires_a_matching_confirmation() -> None:
    completed = _run(
        "--database-url",
        "postgresql+psycopg://user@127.0.0.1:5432/sofra_refund_audit",
        "--confirm-database",
        "elsewhere",
    )
    assert completed.returncode == 2
    assert "confirm-database" in completed.stderr


def test_probe_without_a_database_reports_gaps_and_writes_nothing() -> None:
    # The suite exports TEST_DATABASE_URL; an unconfigured environment is what
    # this test is about, so drop both defaults explicitly.
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"TEST_DATABASE_URL", "SOFRA_AUDIT_DATABASE_URL"}
    }
    completed = _run(env=env)
    assert completed.returncode == 1, completed.stderr
    payload = json.loads(completed.stdout)
    checks = {item["check"] for item in payload["checks"]}
    assert {"provider", "alerts", "scheduler", "database"} <= checks
    assert payload["blocking"], "an unconfigured environment must report gaps"
    assert payload["ready_for_sandbox_rehearsal"] is False
    assert "PAYTABS_SERVER_KEY" in completed.stdout  # the name, never the value
    for forbidden in ("sk_live", "Bearer "):
        assert forbidden not in completed.stdout


def test_probe_checks_migrations_and_counts_on_postgres() -> None:
    """The database half of the probe, against the session's disposable cluster.

    The suite already provisions one isolated cluster and keeps it for the whole
    session, so this reuses it read-only instead of nesting a second one (two
    clusters rewriting the same environment variables would disturb the app's
    session engine for later tests).
    """
    url = os.environ["TEST_DATABASE_URL"]
    assert "sofra_test" in url
    completed = _run("--database-url", url, "--confirm-database", "sofra_test")

    payload = json.loads(completed.stdout)
    checks = {item["check"]: item for item in payload["checks"]}
    migrations = checks["migrations"]
    assert migrations["database_revision"] in migrations["code_heads"]
    assert migrations["blocking"] == []
    database = checks["database"]
    assert database["database"] == "sofra_test"
    assert database["missing_tables"] == []
    assert database["blocking"] == []
    assert isinstance(database["refunds_by_status"], dict)
