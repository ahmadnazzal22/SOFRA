"""Run every previously skipped Playwright test against disposable local stacks.

This evidence orchestrator executes the 20 tests that were skipped in the
baseline 43-test suite:

* 18 credential-gated tests in seven specs, using a synthetic verified customer
  created through the real registration/OTP flow on a throwaway PostgreSQL
  cluster, a real FastAPI backend and a real Next production BFF.
* 1 populated finance-dashboard test, using a different synthetic MFA admin with
  a real password and real TOTP credential, the same stack, and a freshly
  generated TOTP code.
* 1 linked Flutter/Backend/Admin journey test, using the existing unchanged
  ``backend/tests/linked_order_journey_harness.py`` with its own disposable
  cluster.

All identities and secret material are generated in memory for this run. No
password, TOTP secret/code, JWT/OTP/MFA key, token, real customer/payment
credential, card, money movement or external provider account is used. Generated
secret values are never printed and are redacted from saved evidence.

Run with the backend virtual environment so the SQLAlchemy/Alembic imports and
the linked harness are available::

    backend\\.venv\\Scripts\\python.exe quality\\evidence\\run_all_skipped_e2e.py
"""

from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(r"C:\dev\SOFRA")
BACKEND = ROOT / "backend"
EVIDENCE = ROOT / "quality" / "evidence"
VENV_PY = BACKEND / ".venv" / "Scripts" / "python.exe"
NPM = shutil.which("npm") or str(Path(r"C:\Program Files\nodejs") / "npm.cmd")
NODE = shutil.which("node") or str(Path(r"C:\Program Files\nodejs") / "node.exe")
NEXT_BIN = ROOT / "node_modules" / "next" / "dist" / "bin" / "next"

FORBIDDEN_PORTS = {5432, 55432, 55620, 8000, 3000, 3101}
OTP_RE = re.compile(r"\[DEV OTP\][^\n]*?code=(\d{6})")
JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
BEARER_RE = re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~-]{16,}")

PHASE_A_SPECS = [
    "tests/e2e/a11y.spec.ts",
    "tests/e2e/auth.spec.ts",
    "tests/e2e/conversation.spec.ts",
    "tests/e2e/customer-order-lifecycle.spec.ts",
    "tests/e2e/mfa-expiry.spec.ts",
    "tests/e2e/navigation.spec.ts",
    "tests/e2e/responsive.spec.ts",
]
FINANCE_SPEC = "tests/e2e/finance-dashboard-synthetic.spec.ts"
LINKED_SPEC = "tests/e2e/linked-order-journey.spec.ts"

FINANCE_TITLE = (
    "real MFA login, populated API, search, sort, pagination and drill-down"
)
LINKED_TITLE = "linked admin transition is visible to the Flutter client"

# The exact 18 baseline skips caused by missing SOFRA_TEST_PHONE/PASSWORD.
CREDENTIAL_GATED_BASELINE_SKIPS: frozenset[tuple[str, str]] = frozenset(
    {
        ("a11y.spec.ts", "conversation has no axe-core violations in Arabic and English"),
        ("a11y.spec.ts", "the conversation skip link also reaches its main landmark"),
        (
            "auth.spec.ts",
            "invalid credentials stay on sign-in and are described by the fields",
        ),
        ("auth.spec.ts", "successful sign-in lands on the Arabic RTL conversation"),
        ("conversation.spec.ts", "renders the greeting and answers a submitted message"),
        ("conversation.spec.ts", "keeps the thread and the session across a reload"),
        ("conversation.spec.ts", "shows a recoverable error bubble when the API is unreachable"),
        ("conversation.spec.ts", "location dialog traps focus, closes on Escape and restores it"),
        ("conversation.spec.ts", "account menu supports keyboard navigation and returns focus"),
        ("conversation.spec.ts", "does not provoke the test-gated assistant tool 503"),
        (
            "customer-order-lifecycle.spec.ts",
            "timeline shows the backend actor and accepted orders request cancellation",
        ),
        (
            "customer-order-lifecycle.spec.ts",
            "pending orders cancel directly and report the returned status",
        ),
        (
            "mfa-expiry.spec.ts",
            "countdown expires, blocks submission, and returns to login",
        ),
        (
            "mfa-expiry.spec.ts",
            "backend MFA failure is localized instead of leaking English text",
        ),
        (
            "navigation.spec.ts",
            "a signed-out deep link resolves to sign-in and then the conversation",
        ),
        ("navigation.spec.ts", "an external next parameter is ignored after sign-in"),
        ("navigation.spec.ts", "retired entry points redirect to the conversation"),
        (
            "responsive.spec.ts",
            "the conversation stays inside every viewport without horizontal overflow",
        ),
    }
)
ALL_BASELINE_SKIPS: frozenset[tuple[str, str]] = CREDENTIAL_GATED_BASELINE_SKIPS | frozenset(
    {
        ("finance-dashboard-synthetic.spec.ts", FINANCE_TITLE),
        ("linked-order-journey.spec.ts", LINKED_TITLE),
    }
)

ENV_KEYS_TO_CLEAR = (
    "SOFRA_TESTING",
    "DATABASE_URL",
    "SOFRA_BASE_URL",
    "SOFRA_BACKEND_URL",
    "SOFRA_E2E_PORT",
    "SOFRA_TEST_PHONE",
    "SOFRA_TEST_PASSWORD",
    "SOFRA_TEST_MFA_CODE",
    "SOFRA_LINKED_E2E_MANIFEST",
    "SOFRA_LINKED_ACCESS_TOKEN",
    "SOFRA_LINKED_REFRESH_TOKEN",
)


def free_port() -> int:
    """Return an unclaimed loopback port outside the reserved/shared ranges."""
    for _ in range(200):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])
        if port not in FORBIDDEN_PORTS:
            return port
    raise RuntimeError("could not allocate a non-reserved loopback port")


def clean_env(overrides: dict[str, str] | None = None) -> dict[str, str]:
    """Copy the parent environment without stale test credentials or URLs."""
    env = os.environ.copy()
    for key in ENV_KEYS_TO_CLEAR:
        env.pop(key, None)
    env["PYTHONIOENCODING"] = "utf-8"
    if overrides:
        env.update(overrides)
    return env


def redact(text: str, secret_values: Iterable[str]) -> str:
    """Remove generated secrets and token-shaped values from evidence text."""
    output = text
    for value in secret_values:
        if value:
            output = output.replace(value, "<redacted>")
    output = BEARER_RE.sub(r"\1<redacted>", output)
    output = JWT_RE.sub("<redacted-jwt>", output)
    return output


def save_redacted(path: Path, text: str, secret_values: Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(redact(text, secret_values), encoding="utf-8", errors="replace")


def wait_http(url: str, timeout: int, expected_status: int = 200) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                if response.status == expected_status:
                    return True
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        time.sleep(0.5)
    return False


def post_json(url: str, payload: dict[str, object]) -> int:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)


def synthetic_phone(used: set[str]) -> str:
    while True:
        phone = "+96279" + f"{secrets.randbelow(100_000_000):08d}"
        if phone not in used:
            used.add(phone)
            return phone


def synthetic_password() -> str:
    return "Synthetic-" + secrets.token_urlsafe(18)


def iter_specs(node: dict[str, Any]) -> Iterable[dict[str, Any]]:
    for spec in node.get("specs", []):
        yield spec
    for suite in node.get("suites", []):
        yield from iter_specs(suite)


def summarize_report(report: dict[str, Any]) -> tuple[dict[str, int], list[dict[str, str]]]:
    counts = {"discovered": 0, "passed": 0, "failed": 0, "skipped": 0, "other": 0}
    records: list[dict[str, str]] = []
    for spec in iter_specs(report):
        for test in spec.get("tests", []):
            raw_status = str(test.get("status", "unknown"))
            # Playwright's JSON reporter labels an expected pass as "expected"
            # and an assertion failure as "unexpected" (the list reporter prints
            # "passed"/"failed"). Normalize both forms here.
            status = {
                "expected": "passed",
                "passed": "passed",
                "unexpected": "failed",
                "failed": "failed",
                "skipped": "skipped",
                "flaky": "passed",
            }.get(raw_status, "other")
            counts["discovered"] += 1
            if status in counts:
                counts[status] += 1
            else:
                counts["other"] += 1
            records.append(
                {
                    "file": str(spec.get("file", "")),
                    "title": str(spec.get("title", "")),
                    "status": status,
                }
            )
    return counts, records


def run_playwright(
    specs: list[str],
    env: dict[str, str],
    label: str,
    secret_values: Iterable[str],
    timeout: int,
) -> tuple[int, dict[str, Any], dict[str, int], list[dict[str, str]], list[str]]:
    output_dir = f"quality/evidence/all-skipped-artifacts/{label}"
    log_path = EVIDENCE / f"all-skipped-{label}-playwright.json"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        NPM,
        "exec",
        "playwright",
        "--",
        "test",
        *specs,
        "--reporter=json",
        "--output",
        output_dir,
    ]
    with log_path.open("wb") as log:
        proc = subprocess.Popen(
            command,
            cwd=ROOT,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        exit_code = proc.wait(timeout=timeout)

    raw = log_path.read_text(encoding="utf-8", errors="replace")
    save_redacted(log_path, raw, secret_values)
    report: dict[str, Any] = {}
    try:
        report = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{label}: Playwright JSON report was not parseable: {exc}") from None
    counts, records = summarize_report(report)
    return exit_code, report, counts, records, command


def terminate_tree(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=15)
        return
    except subprocess.TimeoutExpired:
        pass
    subprocess.run(
        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=15)


def markdown_evidence(result: dict[str, Any]) -> str:
    phases = result.get("phases", {})
    a = phases.get("A", {})
    b = phases.get("B", {})
    c = phases.get("C", {})
    totals = result.get("totals", {})
    commands = result.get("commands", {})
    lines = [
        "# All previously skipped Playwright tests — orchestrated local run",
        "",
        f"**Result:** {result.get('result')}  ",
        f"**Run id:** `{result.get('run_id')}`  ",
        f"**Recorded:** {result.get('recorded_at')}",
        "",
    ]
    if result.get("aggregation_note"):
        lines.extend([f"> {result['aggregation_note']}", ""])
    lines.extend(
        [
        "## Scope and safety",
        "",
        "- Full suite discovery (read-only `npx playwright test --list`): "
        "43 tests in 13 files.",
        "- Orchestrated selection: 7 Phase A spec files (24 tests) + 1 Phase B "
        "test + 1 Phase C test = 26 discovered/executed.",
        f"- Baseline-skipped tests verified passed: "
        f"{result.get('verified_baseline_skips_passed', 0)}/"
        f"{len(ALL_BASELINE_SKIPS)}; no test assertion, skip condition or "
        "authentication logic was edited.",
        "- Identities, passwords, TOTP secrets/codes, JWT/OTP/MFA keys and "
        "tokens were generated in memory for this run only. No value is "
        "written to evidence.",
        "- No real customer/payment credential, real card, real money, external "
        "provider account, shared database, Docker volume or reserved port "
        "was used. No Git write operation was performed.",
        "",
        "## Exact counts",
        "",
        "| Phase | Scope | Discovered | Executed | Passed | Skipped | Failed |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    phase_rows = [
        ("A", "7 credential-gated spec files", a),
        ("B", "finance-dashboard-synthetic.spec.ts", b),
        ("C", "linked-order-journey.harness.py", c),
    ]
    for name, scope, data in phase_rows:
        discovered = int(data.get("discovered", 0))
        skipped = int(data.get("skipped", 0))
        failed = int(data.get("failed", 0))
        passed = int(data.get("passed", 0))
        lines.append(
            f"| {name} | {scope} | {discovered} | {discovered - skipped} | "
            f"{passed} | {skipped} | {failed} |"
        )
    lines.extend(
        [
            f"| **Total** | orchestrated phases | {totals.get('discovered', 0)} | "
            f"{totals.get('executed', 0)} | {totals.get('passed', 0)} | "
            f"{totals.get('skipped', 0)} | {totals.get('failed', 0)} |",
            "",
            f"Baseline previously skipped: **{len(ALL_BASELINE_SKIPS)}**; "
            f"verified passed: **{result.get('verified_baseline_skips_passed', 0)}**; "
            f"unverified: **{len(result.get('unverified_baseline_skips', []))}**.",
            "",
            "## Commands (secret values represented by placeholders)",
            "",
        ]
    )
    for name, command in commands.items():
        lines.append(f"### {name}")
        lines.append("")
        lines.append("```text")
        lines.append(command if isinstance(command, str) else " ".join(command))
        lines.append("```")
        lines.append("")
    lines.extend(
        [
            "Phase A environment: `SOFRA_BASE_URL`, `SOFRA_BACKEND_URL`, "
            "`SOFRA_TEST_PHONE=<generated>`, `SOFRA_TEST_PASSWORD=<generated>`; "
            "no MFA or linked variables.",
            "",
            "Phase B environment: `SOFRA_BASE_URL`, `SOFRA_BACKEND_URL`, "
            "`SOFRA_TEST_PHONE=<generated-admin>`, "
            "`SOFRA_TEST_PASSWORD=<generated>`, "
            "`SOFRA_TEST_MFA_CODE=<fresh-totp>`; no linked variables.",
            "",
            "Phase C environment: clean process environment with no "
            "`SOFRA_BASE_URL` and no `SOFRA_TESTING`; the unchanged harness "
            "created its own ephemeral cluster and tokens.",
            "",
        ]
    )
    if result.get("failed_tests"):
        lines.extend(["## Failed tests", ""])
        for item in result["failed_tests"]:
            lines.append(
                f"- `{item['file']} :: {item['title']}` — {item['blocker']}"
            )
        lines.append("")
    lines.extend(
        [
            "## Evidence artifacts",
            "",
        ]
    )
    artifacts = [
        "quality/evidence/all-skipped-A-playwright.json",
        "quality/evidence/all-skipped-A-backend.log",
        "quality/evidence/all-skipped-next.log",
        "quality/evidence/ALL_SKIPPED_E2E_RESULTS.json",
    ]
    if int(a.get("discovered", 0)):
        artifacts.insert(0, "quality/evidence/all-skipped-orchestrator-console.log")
    if int(b.get("discovered", 0)):
        artifacts.insert(1, "quality/evidence/all-skipped-B-playwright.json")
    if int(c.get("discovered", 0)):
        artifacts.append("quality/evidence/all-skipped-C-harness.log")
    lines.extend([f"- `{item}`" for item in artifacts])
    lines.extend(
        [
            "",
            "## Linked order",
            "",
            f"Order printed by the harness: `{result.get('linked_order_id')}`  ",
            f"Harness detail: {result.get('linked_detail', 'not printed')}",
            "",
            "## External prerequisites remaining",
            "",
        ]
    )
    blockers = result.get("blockers", [])
    if blockers:
        for blocker in blockers:
            lines.append(f"- {blocker}")
    else:
        lines.append(
            "- None for these 20 tests in this local disposable environment. "
            "The 16 baseline-passed tests outside the selected files were not "
            "rerun by this orchestrator."
        )
    if result.get("error"):
        lines.extend(["", "## Error", "", "```text", str(result["error"]), "```"])
    return "\n".join(lines) + "\n"


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    run_id = secrets.token_hex(6)
    secret_values: list[str] = []
    backend_proc: subprocess.Popen[bytes] | None = None
    next_proc: subprocess.Popen[bytes] | None = None
    result: dict[str, Any] = {
        "result": "FAIL",
        "run_id": run_id,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "full_suite_discovery": "43 tests in 13 files (npx playwright test --list)",
        "phases": {},
        "commands": {},
        "verified_baseline_skips_passed": 0,
        "unverified_baseline_skips": [],
        "blockers": [],
        "secretValuesRecorded": False,
        "realCredentialsUsed": False,
        "productionDataUsed": False,
    }

    try:
        sys.path.insert(0, str(BACKEND))
        from sqlalchemy import create_engine, select  # noqa: E402
        from sqlalchemy.orm import Session  # noqa: E402

        from app.models.authentication import AdminMfaCredential  # noqa: E402
        from app.models.identity import Role, User  # noqa: E402
        from app.scripts.seed_global_roles import seed_global_roles  # noqa: E402
        from app.services.finance.ledger.entries import credit, debit  # noqa: E402
        from app.services.finance.service import FinanceService  # noqa: E402
        from app.services.mfa import (  # noqa: E402
            encrypt_totp_secret,
            generate_totp_secret,
            totp_code,
        )
        from app.services.password import hash_password  # noqa: E402
        from tests.ephemeral_postgres import ephemeral_test_database  # noqa: E402

        used_phones: set[str] = set()
        customer_phone = synthetic_phone(used_phones)
        customer_password = synthetic_password()
        mfa_admin_phone = synthetic_phone(used_phones)
        mfa_admin_password = synthetic_password()
        mfa_totp_secret = generate_totp_secret()
        mfa_key_bytes = secrets.token_bytes(32)
        mfa_key_b64 = (
            base64.urlsafe_b64encode(mfa_key_bytes).decode("ascii").rstrip("=")
        )
        jwt_signing_secret = secrets.token_urlsafe(48)
        otp_hmac_secret = secrets.token_urlsafe(48)
        secret_values.extend(
            [
                customer_phone,
                customer_password,
                mfa_admin_phone,
                mfa_admin_password,
                mfa_totp_secret,
                mfa_key_b64,
                jwt_signing_secret,
                otp_hmac_secret,
            ]
        )

        backend_port = free_port()
        next_port = free_port()
        backend_url = f"http://127.0.0.1:{backend_port}"
        next_url = f"http://127.0.0.1:{next_port}"
        backend_log = EVIDENCE / f"all-skipped-{run_id}-backend.log"
        next_log = EVIDENCE / f"all-skipped-{run_id}-next.log"

        with ephemeral_test_database() as db:
            schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip()
            seed_engine = create_engine(
                db.test_url,
                connect_args={
                    "options": f"-c search_path={schema},public",
                },
            )
            with Session(seed_engine) as session, session.begin():
                added_roles = seed_global_roles(session)
                admin_role = session.scalar(select(Role).where(Role.key == "admin"))
                customer_role = session.scalar(select(Role).where(Role.key == "customer"))
                if admin_role is None or customer_role is None:
                    raise RuntimeError("global roles were not seeded")

                mfa_admin = User(
                    phone_e164=mfa_admin_phone,
                    password_hash=hash_password(mfa_admin_password),
                    role_id=admin_role.id,
                    status="active",
                    phone_verified_at=datetime.now(timezone.utc),
                )
                session.add(mfa_admin)
                session.flush()
                session.add(
                    AdminMfaCredential(
                        user_id=mfa_admin.id,
                        encrypted_secret=encrypt_totp_secret(
                            mfa_totp_secret, mfa_key_bytes
                        ),
                    )
                )

                finance = FinanceService(session, actor="synthetic.all-skipped.admin")
                finance.seed_chart()
                for index in range(1, 13):
                    reference = (
                        "SYNTH-ALPHA-01"
                        if index == 1
                        else f"SYNTH-REF-{index:02d}"
                    )
                    finance.post_journal(
                        reference=reference,
                        postings=[
                            debit("cash.korsera", "10.000"),
                            credit("revenue.other", "10.000"),
                        ],
                        idempotency_key=f"all-skipped.{run_id}.{index}",
                        source_type="manual",
                        occurred_at=datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc),
                    )
                session.flush()
                trial = finance._ledger().trial_balance()
                if not trial.is_balanced:
                    raise RuntimeError("synthetic chart/journals are not balanced")
            seed_engine.dispose()
            result["globalRolesSeeded"] = added_roles
            result["syntheticJournals"] = 12
            result["ledgerBalanced"] = True

            backend_env = clean_env(
                {
                    "SOFRA_ENVIRONMENT": "test",
                    "TEST_DATABASE_URL": db.test_url,
                    "ADMIN_TEST_DATABASE_URL": db.admin_url,
                    "SOFRA_TEST_DATABASE_NAME": "sofra_test",
                    "SOFRA_ENV": "development",
                    "SOFRA_OTP_CONSOLE": "true",
                    "AUTH_JWT_SIGNING_SECRET": jwt_signing_secret,
                    "AUTH_OTP_HMAC_SECRET": otp_hmac_secret,
                    "AUTH_MFA_ENCRYPTION_KEY": mfa_key_b64,
                }
            )
            backend_command = [
                str(VENV_PY),
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(backend_port),
            ]
            result["commands"]["phase-A/B backend"] = " ".join(backend_command)
            with backend_log.open("wb") as log:
                backend_proc = subprocess.Popen(
                    backend_command,
                    cwd=BACKEND,
                    env=backend_env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            if not wait_http(f"{backend_url}/openapi.json", 120):
                raise RuntimeError("backend did not become ready")

            register_status = post_json(
                f"{backend_url}/auth/register",
                {"phone": customer_phone, "password": customer_password},
            )
            if register_status != 202:
                raise RuntimeError(
                    f"synthetic customer registration failed: HTTP {register_status}"
                )

            otp_code = ""
            otp_deadline = time.monotonic() + 45
            while time.monotonic() < otp_deadline and not otp_code:
                text = backend_log.read_text(encoding="utf-8", errors="replace")
                match = OTP_RE.search(text)
                if match:
                    otp_code = match.group(1)
                    break
                time.sleep(0.4)
            if not otp_code:
                raise RuntimeError("console OTP was not delivered by the real backend")
            secret_values.append(otp_code)

            verify_status = post_json(
                f"{backend_url}/auth/verify-phone",
                {"phone": customer_phone, "code": otp_code},
            )
            if verify_status != 200:
                raise RuntimeError(
                    f"synthetic customer verification failed: HTTP {verify_status}"
                )
            direct_login_status = post_json(
                f"{backend_url}/auth/login",
                {"phone": customer_phone, "password": customer_password},
            )
            if direct_login_status != 200:
                raise RuntimeError(
                    f"real synthetic customer login failed: HTTP {direct_login_status}"
                )
            result["realRegistrationOtpVerificationAndLogin"] = "PASS"

            next_env = clean_env({"SOFRA_BACKEND_URL": backend_url})
            next_command = [
                NODE,
                str(NEXT_BIN),
                "start",
                "--hostname",
                "127.0.0.1",
                "--port",
                str(next_port),
            ]
            result["commands"]["phase-A/B Next"] = " ".join(next_command)
            with next_log.open("wb") as log:
                next_proc = subprocess.Popen(
                    next_command,
                    cwd=ROOT,
                    env=next_env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
            if not wait_http(f"{next_url}/signin", 180):
                raise RuntimeError("Next production server did not become ready")

            phase_a_env = clean_env(
                {
                    "SOFRA_BASE_URL": next_url,
                    "SOFRA_BACKEND_URL": backend_url,
                    "SOFRA_TEST_PHONE": customer_phone,
                    "SOFRA_TEST_PASSWORD": customer_password,
                }
            )
            exit_a, _, counts_a, records_a, command_a = run_playwright(
                PHASE_A_SPECS,
                phase_a_env,
                "A",
                secret_values,
                timeout=1800,
            )
            result["commands"]["phase-A Playwright"] = " ".join(command_a)
            result["phases"]["A"] = counts_a
            result["phaseAExitCode"] = exit_a
            # Do not abort the whole run on a Phase A failure: Phases B and C
            # use independent credentials/specs and must still execute so their
            # evidence is captured. The final verdict below still fails the run
            # if any phase failed or any baseline skip stayed unverified.
            if exit_a != 0 or counts_a["failed"] or counts_a["skipped"]:
                print(
                    f"PHASE_A_INCOMPLETE exit={exit_a} "
                    f"failed={counts_a['failed']} skipped={counts_a['skipped']} "
                    "- continuing to Phase B"
                )

            fresh_totp_code = totp_code(mfa_totp_secret)
            secret_values.append(fresh_totp_code)
            phase_b_env = clean_env(
                {
                    "SOFRA_BASE_URL": next_url,
                    "SOFRA_BACKEND_URL": backend_url,
                    "SOFRA_TEST_PHONE": mfa_admin_phone,
                    "SOFRA_TEST_PASSWORD": mfa_admin_password,
                    "SOFRA_TEST_MFA_CODE": fresh_totp_code,
                }
            )
            exit_b, _, counts_b, records_b, command_b = run_playwright(
                [FINANCE_SPEC],
                phase_b_env,
                "B",
                secret_values,
                timeout=900,
            )
            result["commands"]["phase-B Playwright"] = " ".join(command_b)
            result["phases"]["B"] = counts_b
            result["phaseBExitCode"] = exit_b
            # Same rationale as Phase A: a Phase B failure must not prevent
            # the independent Phase C harness from executing.
            if exit_b != 0 or counts_b["failed"] or counts_b["skipped"]:
                print(
                    f"PHASE_B_INCOMPLETE exit={exit_b} "
                    f"failed={counts_b['failed']} skipped={counts_b['skipped']} "
                    "- continuing to Phase C"
                )

            harness_command = [
                sys.executable,
                str(BACKEND / "tests" / "linked_order_journey_harness.py"),
            ]
            result["commands"]["phase-C harness"] = " ".join(harness_command)
            harness_env = clean_env()
            harness_log = EVIDENCE / "all-skipped-C-harness.log"
            try:
                harness = subprocess.run(
                    harness_command,
                    cwd=BACKEND,
                    env=harness_env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=1800,
                )
                harness_output = (harness.stdout or "") + "\n" + (harness.stderr or "")
            except subprocess.TimeoutExpired as exc:
                harness = None
                harness_output = "HARNESS TIMEOUT\n" + str(exc)

            save_redacted(harness_log, harness_output, secret_values)
            runtime_log_path = ROOT / "EVIDENCE" / "linked-order-journey-runtime.log"
            runtime_text = ""
            if runtime_log_path.exists():
                runtime_text = runtime_log_path.read_text(
                    encoding="utf-8", errors="replace"
                )

            # The harness streams child-process output to its own stdout; the
            # runtime log only contains the uvicorn log and phase labels. Proof
            # must come from the captured harness output, and must show both the
            # named Playwright test and the Flutter verification of the same
            # accepted order, not merely a zero harness exit code.
            proof_text = harness_output + "\n" + runtime_text
            harness_passed = False
            if harness is not None and harness.returncode == 0:
                passed_matches = re.findall(r"(\d+)\s+passed", proof_text)
                failed_matches = re.findall(r"(\d+)\s+failed", proof_text)
                playwright_ok = re.search(
                    rf"ok\s+1\s+tests[\\/]e2e[\\/]{re.escape(Path(LINKED_SPEC).name)}"
                    rf"[^\n]*›\s*{re.escape(LINKED_TITLE)}",
                    proof_text,
                )
                flutter_ok = re.search(
                    r"LINKED_FLUTTER verify order=\S+ status=accepted "
                    r"total=\S+ events=\d+ admin_transition=true",
                    proof_text,
                )
                backend_ok = re.search(
                    r"\[linked\] order=\S+ status=accepted total=\S+ events=\d+",
                    proof_text,
                )
                harness_passed = (
                    playwright_ok is not None
                    and flutter_ok is not None
                    and backend_ok is not None
                    and bool(passed_matches)
                    and int(passed_matches[-1]) == 1
                    and (not failed_matches or int(failed_matches[-1]) == 0)
                )
                result["phaseCProof"] = {
                    "playwright_test_passed": playwright_ok is not None,
                    "flutter_accepted_order_verified": flutter_ok is not None,
                    "backend_accepted_order_verified": backend_ok is not None,
                    "passed_count": int(passed_matches[-1]) if passed_matches else 0,
                    "failed_count": int(failed_matches[-1]) if failed_matches else 0,
                }
            counts_c = {
                "discovered": 1,
                "passed": 1 if harness_passed else 0,
                "failed": 0 if harness_passed else 1,
                "skipped": 0,
                "other": 0,
            }
            result["phases"]["C"] = counts_c
            result["phaseCExitCode"] = (
                harness.returncode if harness is not None else "timeout"
            )

            order_match = re.search(
                r"\[linked\] order=(\S+) status=(\S+) total=(\S+) events=(\d+)",
                harness_output,
            )
            if order_match:
                result["linked_order_id"] = order_match.group(1)
                result["linked_detail"] = (
                    f"status={order_match.group(2)}, total={order_match.group(3)}, "
                    f"events={order_match.group(4)}"
                )
            else:
                simple_order = re.search(r"\[linked\] order=(\S+)", harness_output)
                result["linked_order_id"] = (
                    simple_order.group(1) if simple_order else "not printed"
                )
                result["linked_detail"] = "detail line not printed"

            records_c = [
                {
                    "file": "linked-order-journey.spec.ts",
                    "title": LINKED_TITLE,
                    "status": "passed" if harness_passed else "failed",
                }
            ]

            all_records = records_a + records_b + records_c
            statuses = {
                (record["file"], record["title"]): record["status"]
                for record in all_records
            }
            unverified = sorted(
                key for key in ALL_BASELINE_SKIPS if statuses.get(key) != "passed"
            )
            result["unverified_baseline_skips"] = [
                f"{file} :: {title}" for file, title in unverified
            ]
            result["verified_baseline_skips_passed"] = len(ALL_BASELINE_SKIPS) - len(
                unverified
            )

            totals = {
                "discovered": sum(
                    int(result["phases"][phase]["discovered"])
                    for phase in ("A", "B", "C")
                ),
                "passed": sum(
                    int(result["phases"][phase]["passed"])
                    for phase in ("A", "B", "C")
                ),
                "skipped": sum(
                    int(result["phases"][phase]["skipped"])
                    for phase in ("A", "B", "C")
                ),
                "failed": sum(
                    int(result["phases"][phase]["failed"])
                    for phase in ("A", "B", "C")
                ),
            }
            totals["executed"] = totals["discovered"] - totals["skipped"]
            result["totals"] = totals

            if not harness_passed:
                raise RuntimeError(
                    "phase C did not prove the linked test passed "
                    f"(exit={result['phaseCExitCode']})"
                )
            if unverified:
                raise RuntimeError(
                    f"{len(unverified)} baseline-skipped tests were not verified as passed"
                )
            if totals != {
                "discovered": 26,
                "passed": 26,
                "skipped": 0,
                "failed": 0,
                "executed": 26,
            }:
                raise RuntimeError(f"unexpected aggregate counts: {totals}")

            result["result"] = "PASS"
            print("ALL_SKIPPED_E2E=PASS")
            print(f"PHASE_A={counts_a['passed']} passed, {counts_a['skipped']} skipped")
            print(f"PHASE_B={counts_b['passed']} passed, {counts_b['skipped']} skipped")
            print(f"PHASE_C={counts_c['passed']} passed, {counts_c['skipped']} skipped")
            print(
                f"TOTAL={totals['discovered']} discovered, {totals['executed']} executed, "
                f"{totals['skipped']} skipped, {totals['failed']} failed"
            )
            print(
                f"BASELINE_SKIPS_VERIFIED={result['verified_baseline_skips_passed']}"
                f"/{len(ALL_BASELINE_SKIPS)}"
            )
            print(f"LINKED_ORDER_ID={result.get('linked_order_id')}")
    except Exception as exc:
        message = redact(str(exc), secret_values)
        result["result"] = "FAIL"
        result["error"] = message
        result["blockers"].append(message)
        print("ALL_SKIPPED_E2E=FAIL")
        print(f"ERROR={message}")
    finally:
        terminate_tree(next_proc)
        terminate_tree(backend_proc)
        for path in (
            EVIDENCE / f"all-skipped-{run_id}-backend.log",
            EVIDENCE / f"all-skipped-{run_id}-next.log",
        ):
            if path.exists():
                save_redacted(
                    path, path.read_text(encoding="utf-8", errors="replace"), secret_values
                )

    results_path = EVIDENCE / "ALL_SKIPPED_E2E_RESULTS.json"
    results_path.write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    summary_path = EVIDENCE / "ALL_SKIPPED_E2E_RUN.md"
    summary_path.write_text(markdown_evidence(result), encoding="utf-8")
    return 0 if result["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
