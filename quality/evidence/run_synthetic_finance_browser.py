"""Synthetic, isolated finance dashboard verification (B5).

Creates a throwaway random-port PostgreSQL cluster, seeds the approved chart of
accounts and 12 balanced synthetic journals, creates a synthetic administrator
with a real password and real TOTP MFA credential, then drives the real backend,
real Next BFF and real Chrome browser.

Everything is synthetic and local-only. No production data, shared/dev/prod
database, real credential or auth bypass is used. Generated secret material
stays in this process; only status codes and redacted facts are recorded.
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"C:\dev\SOFRA")
BACKEND = ROOT / "backend"
REPORTS = ROOT / "quality" / "reports"
VENV_PY = BACKEND / ".venv" / "Scripts" / "python.exe"
NPM = r"C:\Program Files\nodejs\npm.cmd"
ADMIN_PHONE = "+962790000777"
ADMIN_PASSWORD = "Synth-Finance-2026-Phase9"
API_ADMIN_PHONE = "+962790000779"
API_ADMIN_PASSWORD = "Synth-Finance-Api-2026-P9"
CUSTOMER_PHONE = "+962790000778"
CUSTOMER_PASSWORD = "Synth-Customer-2026-P9"
SEARCH_TOKEN = "SYNTH-ALPHA"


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


def request_json(
    method: str, url: str, payload: dict[str, object] | None = None, token: str | None = None
) -> tuple[int, str]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, response.read().decode("utf-8", "replace")[:800]
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")[:800]


def main() -> int:
    REPORTS.mkdir(parents=True, exist_ok=True)
    backend_log = REPORTS / "phase9-closure-finance-backend.log"
    playwright_log = REPORTS / "phase9-closure-finance-browser.log"
    summary_path = REPORTS / "phase9-closure-finance-summary.json"

    result: dict[str, object] = {
        "target": "http://127.0.0.1:3000/manage/finance (synthetic data only)",
        "backend": "http://127.0.0.1:8000 (ephemeral random-port PostgreSQL)",
        "productionDataUsed": False,
        "sharedDatabaseUsed": False,
        "authBypassUsed": False,
        "secretValuesRecorded": False,
        "syntheticScopeOnly": True,
    }

    if not port_free(8000):
        result.update(result="FAIL", error="ports 8000/3000 not free; refusing to touch unknown listeners")
        summary_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print("SYNTHETIC_FINANCE_RUN=FAIL")
        return 1

    sys.path.insert(0, str(BACKEND))
    from sqlalchemy import create_engine, select  # noqa: E402
    from sqlalchemy.orm import Session  # noqa: E402

    from app.models.authentication import AdminMfaCredential  # noqa: E402
    from app.models.identity import Role, User  # noqa: E402
    from app.scripts.seed_global_roles import seed_global_roles  # noqa: E402
    from app.services.finance.ledger.entries import credit, debit  # noqa: E402
    from app.services.finance.service import FinanceService  # noqa: E402
    from app.services.mfa import encrypt_totp_secret, generate_totp_secret, totp_code  # noqa: E402
    from app.services.password import hash_password  # noqa: E402
    from tests.ephemeral_postgres import ephemeral_test_database  # noqa: E402

    backend_proc = None
    try:
        with ephemeral_test_database() as db:
            result["databasePort"] = db.port
            result["databaseName"] = "sofra_test (disposable)"

            jwt_secret = secrets.token_urlsafe(48)
            otp_secret = secrets.token_urlsafe(48)
            mfa_value = secrets.token_urlsafe(32)
            mfa_key = base64.urlsafe_b64decode(mfa_value + "=" * (-len(mfa_value) % 4))

            seed_engine = create_engine(db.test_url)
            with Session(seed_engine) as session, session.begin():
                added = seed_global_roles(session)
                result["globalRolesSeeded"] = added

                admin_role = session.scalar(select(Role).where(Role.key == "admin"))
                customer_role = session.scalar(select(Role).where(Role.key == "customer"))
                assert admin_role is not None and customer_role is not None

                admin = User(
                    phone_e164=ADMIN_PHONE,
                    password_hash=hash_password(ADMIN_PASSWORD),
                    role_id=admin_role.id,
                    status="active",
                    phone_verified_at=datetime.now(timezone.utc),
                )
                api_admin = User(
                    phone_e164=API_ADMIN_PHONE,
                    password_hash=hash_password(API_ADMIN_PASSWORD),
                    role_id=admin_role.id,
                    status="active",
                    phone_verified_at=datetime.now(timezone.utc),
                )
                customer = User(
                    phone_e164=CUSTOMER_PHONE,
                    password_hash=hash_password(CUSTOMER_PASSWORD),
                    role_id=customer_role.id,
                    status="active",
                    phone_verified_at=datetime.now(timezone.utc),
                )
                session.add_all([admin, api_admin, customer])
                session.flush()

                # Two admins with independent TOTP secrets: the API-level
                # check consumes one code, and TOTP replay protection would
                # reject reusing the same code for the browser login.
                totp_secret = generate_totp_secret()
                api_totp_secret = generate_totp_secret()
                session.add_all(
                    [
                        AdminMfaCredential(
                            user_id=admin.id,
                            encrypted_secret=encrypt_totp_secret(totp_secret, mfa_key),
                        ),
                        AdminMfaCredential(
                            user_id=api_admin.id,
                            encrypted_secret=encrypt_totp_secret(api_totp_secret, mfa_key),
                        ),
                    ]
                )

                service = FinanceService(session, actor="synthetic.browser.admin")
                service.seed_chart()
                for index in range(1, 13):
                    reference = (
                        f"{SEARCH_TOKEN}-{index:02d}"
                        if index == 1
                        else f"SYNTH-REF-{index:02d}"
                    )
                    service.post_journal(
                        reference=reference,
                        postings=[
                            debit("cash.korsera", "10.000"),
                            credit("revenue.other", "10.000"),
                        ],
                        idempotency_key=f"synthetic.browser.{index}",
                        source_type="manual",
                        occurred_at=datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc),
                    )
                session.flush()
                trial = service._ledger().trial_balance()
                result["syntheticTrialBalance"] = {
                    "balanced": trial.is_balanced,
                    "journalledEntries": 12,
                }
                if not trial.is_balanced:
                    raise RuntimeError("synthetic ledger is not balanced")
            seed_engine.dispose()

            env = os.environ.copy()
            env.update(
                {
                    "SOFRA_ENVIRONMENT": "test",
                    "TEST_DATABASE_URL": db.test_url,
                    "ADMIN_TEST_DATABASE_URL": db.admin_url,
                    "SOFRA_TEST_DATABASE_NAME": "sofra_test",
                    "AUTH_JWT_SIGNING_SECRET": jwt_secret,
                    "AUTH_OTP_HMAC_SECRET": otp_secret,
                    "AUTH_MFA_ENCRYPTION_KEY": mfa_value,
                    "PYTHONIOENCODING": "utf-8",
                }
            )
            env.pop("SOFRA_TESTING", None)
            env.pop("DATABASE_URL", None)
            env.pop("SOFRA_OTP_CONSOLE", None)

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

            # Real login + real MFA verification; challenge flow is preserved.
            status, body = request_json(
                "POST", "http://127.0.0.1:8000/auth/login",
                {"phone": API_ADMIN_PHONE, "password": API_ADMIN_PASSWORD},
            )
            result["adminLoginStatus"] = status
            if status != 200 or "challenge_token" not in body:
                raise RuntimeError(f"admin MFA challenge failed: HTTP {status} {body}")
            challenge = json.loads(body)["challenge_token"]
            status, body = request_json(
                "POST", "http://127.0.0.1:8000/auth/mfa/verify",
                {"challenge_token": challenge, "code": totp_code(api_totp_secret)},
            )
            result["adminMfaVerifyStatus"] = status
            if status != 200 or '"access_token"' not in body:
                raise RuntimeError(f"real MFA verification failed: HTTP {status} {body}")
            result["realAdminMfaLogin"] = "PASS"
            admin_token = json.loads(body)["access_token"]

            status, _ = request_json(
                "GET", "http://127.0.0.1:8000/finance/reports/trial-balance",
                token=admin_token,
            )
            result["adminTrialBalanceApiStatus"] = status
            if status != 200:
                raise RuntimeError(f"admin finance API denied: HTTP {status}")

            status, _ = request_json(
                "POST", "http://127.0.0.1:8000/auth/login",
                {"phone": CUSTOMER_PHONE, "password": CUSTOMER_PASSWORD},
            )
            customer_token = ""
            if status == 200:
                customer_token = json.loads(
                    request_json(
                        "POST", "http://127.0.0.1:8000/auth/login",
                        {"phone": CUSTOMER_PHONE, "password": CUSTOMER_PASSWORD},
                    )[1]
                ).get("access_token", "")
            status, _ = request_json(
                "GET", "http://127.0.0.1:8000/finance/reports/trial-balance",
                token=customer_token,
            )
            result["customerFinanceApiStatus"] = status
            result["rbacIsolation"] = "PASS" if status == 403 else "FAIL"

            # Fresh TOTP for the browser admin (independent API-admin secret
            # was consumed above); no code is reused.
            mfa_code = totp_code(totp_secret)
            browser_env = os.environ.copy()
            browser_env.update(
                {
                    "SOFRA_BASE_URL": "http://127.0.0.1:3000",
                    "SOFRA_BACKEND_URL": "http://127.0.0.1:8000",
                    "SOFRA_TEST_PHONE": ADMIN_PHONE,
                    "SOFRA_TEST_PASSWORD": ADMIN_PASSWORD,
                    "SOFRA_TEST_MFA_CODE": mfa_code,
                    "PYTHONIOENCODING": "utf-8",
                }
            )
            cmd = [
                NPM, "exec", "playwright", "--", "test",
                "tests/e2e/finance-dashboard-synthetic.spec.ts", "--reporter=list",
            ]
            result["playwrightCommand"] = (
                "SOFRA_BASE_URL=http://127.0.0.1:3000 "
                "SOFRA_TEST_PHONE=<synthetic-admin> SOFRA_TEST_PASSWORD=<synthetic> "
                "SOFRA_TEST_MFA_CODE=<totp> SOFRA_BACKEND_URL=http://127.0.0.1:8000 "
                + " ".join(cmd[1:])
            )
            with playwright_log.open("wb") as log:
                proc = subprocess.Popen(
                    cmd, cwd=str(ROOT), env=browser_env,
                    stdout=log, stderr=subprocess.STDOUT,
                )
                exit_code = proc.wait(timeout=900)

            tail = playwright_log.read_text(encoding="utf-8", errors="replace")[-4000:]
            result["playwrightExitCode"] = exit_code
            result["playwrightLog"] = "quality/reports/phase9-closure-finance-browser.log"
            result["playwrightTail"] = tail
            if exit_code != 0:
                raise RuntimeError("synthetic finance Playwright spec failed")
            if result["rbacIsolation"] != "PASS":
                raise RuntimeError("RBAC isolation assertion failed")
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
    print(f"SYNTHETIC_FINANCE_RUN={result.get('result')}")
    if result.get("error"):
        print(f"ERROR={result['error']}")
    return 0 if result.get("result") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
