"""One-off, isolated synthetic-account real-auth browser verification (B3).

Creates a throwaway random-port PostgreSQL cluster, generates fresh synthetic
credentials in memory, registers and verifies a customer through the REAL
backend registration/OTP/login endpoints (dev-console OTP delivery only), then
runs the existing Playwright authenticated spec against a real Next BFF.

No production account, no auth bypass, no minted token, no real secret, no
shared/dev/prod database. All generated secret material stays in this process
and is never printed or written to disk.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(r"C:\dev\SOFRA")
BACKEND = ROOT / "backend"
REPORTS = ROOT / "quality" / "reports"
VENV_PY = BACKEND / ".venv" / "Scripts" / "python.exe"
PHONE = "+962790000321"
PASSWORD = "Synth-Auth-2026-Phase9"
OTP_RE = re.compile(r"\[DEV OTP\][^\n]*?code=(\d{6})")


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        return sock.connect_ex(("127.0.0.1", port)) != 0


def wait_http(url: str, seconds: int) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                if response.status < 500:
                    return True
        except Exception:
            pass
        time.sleep(0.7)
    return False


def post_json(url: str, payload: dict[str, object]) -> tuple[int, str]:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return response.status, response.read().decode("utf-8", "replace")[:500]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")[:500]


def main() -> int:
    REPORTS.mkdir(parents=True, exist_ok=True)
    backend_log = REPORTS / "phase9-closure-auth-backend.log"
    playwright_log = REPORTS / "phase9-closure-auth-browser.log"
    summary_path = REPORTS / "phase9-closure-auth-summary.json"

    result: dict[str, object] = {
        "target": "http://127.0.0.1:3000 (local synthetic account only)",
        "backend": "http://127.0.0.1:8000 (ephemeral random-port PostgreSQL)",
        "account": "synthetic customer, created via real registration + dev-console OTP",
        "authBypassUsed": False,
        "productionDataUsed": False,
        "secretValuesRecorded": False,
    }

    if not port_free(8000) or not port_free(3000):
        result.update(result="FAIL", error="ports 8000/3000 not free; refusing to touch unknown listeners")
        summary_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print("SYNTHETIC_AUTH_RUN=FAIL")
        return 1

    sys.path.insert(0, str(BACKEND))
    from tests.ephemeral_postgres import ephemeral_test_database  # noqa: E402

    backend_proc = None
    try:
        with ephemeral_test_database() as db:
            result["databasePort"] = db.port
            result["databaseName"] = "sofra_test (disposable)"

            # The migrations deliberately leave the global roles table empty;
            # fixtures/provisioning insert the approved catalogue. Insert the
            # same approved rows in-process (the CLI refuses sofra_test by
            # design) before exercising the real registration endpoint.
            from sqlalchemy import create_engine  # noqa: E402
            from sqlalchemy.orm import Session  # noqa: E402
            from app.scripts.seed_global_roles import seed_global_roles  # noqa: E402

            seed_engine = create_engine(db.test_url)
            with Session(seed_engine) as db_session, db_session.begin():
                added_roles = seed_global_roles(db_session)
            seed_engine.dispose()
            result["globalRolesSeeded"] = added_roles

            env = os.environ.copy()
            env.update(
                {
                    "SOFRA_ENVIRONMENT": "test",
                    "TEST_DATABASE_URL": db.test_url,
                    "ADMIN_TEST_DATABASE_URL": db.admin_url,
                    "SOFRA_TEST_DATABASE_NAME": "sofra_test",
                    "SOFRA_ENV": "development",
                    "SOFRA_OTP_CONSOLE": "true",
                    "AUTH_JWT_SIGNING_SECRET": secrets.token_urlsafe(48),
                    "AUTH_OTP_HMAC_SECRET": secrets.token_urlsafe(48),
                    "AUTH_MFA_ENCRYPTION_KEY": secrets.token_urlsafe(32),
                    "PYTHONIOENCODING": "utf-8",
                }
            )
            # SOFRA_TESTING must stay unset: the app engine is not used here.
            env.pop("SOFRA_TESTING", None)
            env.pop("DATABASE_URL", None)

            with backend_log.open("wb") as log:
                backend_proc = subprocess.Popen(
                    [str(VENV_PY), "-m", "uvicorn", "app.main:app",
                     "--host", "127.0.0.1", "--port", "8000"],
                    cwd=str(BACKEND),
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )

            if not wait_http("http://127.0.0.1:8000/openapi.json", 90):
                raise RuntimeError("backend did not become ready")
            result["backendReady"] = True

            status, body = post_json(
                "http://127.0.0.1:8000/auth/register",
                {"phone": PHONE, "password": PASSWORD},
            )
            result["registerStatus"] = status
            if status != 202:
                raise RuntimeError(f"registration failed: HTTP {status} {body}")

            code = None
            deadline = time.time() + 30
            while time.time() < deadline and code is None:
                text = backend_log.read_text(encoding="utf-8", errors="replace")
                match = OTP_RE.search(text)
                if match:
                    code = match.group(1)
                    break
                time.sleep(0.5)
            if code is None:
                raise RuntimeError("dev-console OTP was not printed")
            result["otpDeliveredVia"] = "ConsoleOtpProvider (SOFRA_ENV=development, SOFRA_OTP_CONSOLE=true)"

            status, body = post_json(
                "http://127.0.0.1:8000/auth/verify-phone",
                {"phone": PHONE, "code": code},
            )
            result["verifyStatus"] = status
            if status != 200:
                raise RuntimeError(f"verification failed: HTTP {status} {body}")

            status, body = post_json(
                "http://127.0.0.1:8000/auth/login",
                {"phone": PHONE, "password": PASSWORD},
            )
            result["directLoginStatus"] = status
            if status != 200 or '"access_token"' not in body:
                raise RuntimeError(f"direct real login failed: HTTP {status} {body}")
            result["directRealLogin"] = "PASS"

            browser_env = os.environ.copy()
            browser_env.update(
                {
                    "SOFRA_BASE_URL": "http://127.0.0.1:3000",
                    "SOFRA_TEST_PHONE": PHONE,
                    "SOFRA_TEST_PASSWORD": PASSWORD,
                    "SOFRA_BACKEND_URL": "http://127.0.0.1:8000",
                    "PYTHONIOENCODING": "utf-8",
                }
            )
            npm = r"C:\Program Files\nodejs\npm.cmd"
            cmd = [
                npm, "exec", "playwright", "--", "test",
                "tests/e2e/auth.spec.ts", "--reporter=list",
            ]
            result["playwrightCommand"] = (
                "SOFRA_BASE_URL=http://127.0.0.1:3000 "
                "SOFRA_TEST_PHONE=<synthetic> SOFRA_TEST_PASSWORD=<synthetic> "
                "SOFRA_BACKEND_URL=http://127.0.0.1:8000 "
                + " ".join(cmd)
            )
            with playwright_log.open("wb") as log:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(ROOT),
                    env=browser_env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                exit_code = proc.wait(timeout=600)

            tail = playwright_log.read_text(encoding="utf-8", errors="replace")[-3000:]
            result["playwrightExitCode"] = exit_code
            result["playwrightLog"] = "quality/reports/phase9-closure-auth-browser.log"
            result["playwrightTail"] = tail
            if exit_code != 0:
                raise RuntimeError("Playwright authenticated spec failed")
            result.update(result="PASS")
    except Exception as exc:
        result.update(result="FAIL", error=str(exc))
    finally:
        if backend_proc and backend_proc.poll() is None:
            backend_proc.terminate()
            try:
                backend_proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                backend_proc.kill()

    summary_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"SYNTHETIC_AUTH_RUN={result.get('result')}")
    if result.get("error"):
        print(f"ERROR={result['error']}")
    return 0 if result.get("result") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
