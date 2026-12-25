"""Orchestrate the real Flutter → Backend → Admin → Flutter order journey.

This harness never contacts a shared database. It boots an ephemeral
``sofra_test`` PostgreSQL cluster, a real FastAPI server, and a real Next BFF,
then hands one order id between three client phases. All credentials are
test-only values generated for this run.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app.models.authentication import AdminMfaCredential  # noqa: E402
from app.models.catalog import Branch, BranchItem, Category, Item, Menu  # noqa: E402
from app.models.identity import Role, User  # noqa: E402
from app.services.mfa import (  # noqa: E402
    encrypt_totp_secret,
    generate_totp_secret,
    totp_code,
)
from app.services.password import hash_password  # noqa: E402
from tests.ephemeral_postgres import ephemeral_test_database  # noqa: E402

PROJECT_ROOT = BACKEND_ROOT.parent
EVIDENCE_DIR = PROJECT_ROOT / "EVIDENCE"
MANIFEST = EVIDENCE_DIR / "linked-order-journey-manifest.json"
RUNTIME_LOG = EVIDENCE_DIR / "linked-order-journey-runtime.log"
PASSWORD = "correct-horse-battery-staple"
DART = shutil.which("dart") or str(
    Path(r"C:\dev\flutter-sdk") / "bin" / "dart.bat"
)
NPX = shutil.which("npx") or str(Path(r"C:\Program Files\nodejs") / "npx.CMD")

JWT_SECRET = "j" * 32
OTP_SECRET = "o" * 32
MFA_KEY_BYTES = b"m" * 32
MFA_KEY = base64.urlsafe_b64encode(MFA_KEY_BYTES).decode().rstrip("=")


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def base_environment() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("SOFRA_TESTING", None)
    env.pop("SOFRA_BASE_URL", None)
    env.update(
        SOFRA_ENVIRONMENT="test",
        SOFRA_ENABLE_TEST_CATALOG="1",
        AUTH_JWT_SIGNING_SECRET=JWT_SECRET,
        AUTH_JWT_ALGORITHM="HS256",
        AUTH_JWT_ISSUER="sofra-linked-e2e",
        AUTH_JWT_AUDIENCE="sofra-linked-e2e-api",
        AUTH_OTP_HMAC_SECRET=OTP_SECRET,
        AUTH_MFA_ENCRYPTION_KEY=MFA_KEY,
        AUTH_WHATSAPP_ENABLED="false",
        AUTH_SMS_ENABLED="false",
    )
    return env


def seed_users(database_url: str) -> dict[str, Any]:
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
    engine = create_engine(
        database_url,
        connect_args={"connect_timeout": 5, "options": f"-c search_path={schema},public"},
    )
    try:
        with Session(engine) as db:
            for key in ("customer", "courier", "admin"):
                db.execute(
                    insert(Role)
                    .values(key=key, name=key.title())
                    .on_conflict_do_nothing(index_elements=["key"])
                )
            db.commit()
            roles = {
                role.key: role for role in db.scalars(select(Role)).all()
            }
            customer_phone = "+962790000101"
            admin_phone = "+962790000102"
            now = datetime.now(timezone.utc)
            customer = User(
                phone_e164=customer_phone,
                password_hash=hash_password(PASSWORD),
                role_id=roles["customer"].id,
                status="active",
                phone_verified_at=now,
            )
            admin = User(
                phone_e164=admin_phone,
                password_hash=hash_password(PASSWORD),
                role_id=roles["admin"].id,
                status="active",
                phone_verified_at=now,
            )
            db.add_all([customer, admin])
            db.flush()

            secret = generate_totp_secret()
            db.add(
                AdminMfaCredential(
                    user_id=admin.id,
                    encrypted_secret=encrypt_totp_secret(secret, MFA_KEY_BYTES),
                )
            )
            db.commit()
            return {
                "customer_phone": customer_phone,
                "admin_phone": admin_phone,
                "admin_user_id": str(admin.id),
                "admin_mfa_secret": secret,
            }
    finally:
        engine.dispose()


def seeded_catalog(database_url: str) -> dict[str, Any]:
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
    engine = create_engine(
        database_url,
        connect_args={"connect_timeout": 5, "options": f"-c search_path={schema},public"},
    )
    try:
        with Session(engine) as db:
            row = db.execute(
                select(
                    Branch,
                    Item,
                    func.ST_Y(Branch.location),
                    func.ST_X(Branch.location),
                )
                .join(BranchItem, BranchItem.branch_id == Branch.id)
                .join(Item, Item.id == BranchItem.item_id)
                .join(Category, Category.id == Item.category_id)
                .join(Menu, Menu.id == Category.menu_id)
                .where(
                    Branch.is_test_data.is_(True),
                    Branch.test_data_retired.is_(False),
                    Branch.test_service_status == "open",
                    BranchItem.is_available.is_(True),
                    Item.is_active.is_(True),
                    Category.is_active.is_(True),
                    Menu.is_active.is_(True),
                    Menu.branch_id == Branch.id,
                )
                .order_by(Branch.created_at, Branch.id, Item.id)
                .limit(1)
            ).one()
            branch, item, latitude, longitude = row
            return {
                "branch_id": str(branch.id),
                "item_id": str(item.id),
                "catalog_query": item.name,
                "latitude": float(latitude),
                "longitude": float(longitude),
            }
    finally:
        engine.dispose()


def admin_tokens(base_url: str, phone: str, secret: str) -> dict[str, str]:
    with httpx.Client(base_url=base_url, timeout=15.0) as client:
        challenge = client.post(
            "/auth/login", json={"phone": phone, "password": PASSWORD}
        )
        assert challenge.status_code == 200, challenge.text
        body = challenge.json()
        assert body.get("requires_mfa") is True, body
        verified = client.post(
            "/auth/mfa/verify",
            json={
                "challenge_token": body["challenge_token"],
                "code": totp_code(secret),
            },
        )
        assert verified.status_code == 200, verified.text
        return verified.json()


def wait_for_backend(base_url: str, log: Any) -> None:
    deadline = time.monotonic() + 90
    with httpx.Client(timeout=2.0) as client:
        while time.monotonic() < deadline:
            try:
                if client.get(f"{base_url}/openapi.json").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.4)
    raise RuntimeError(f"Backend did not start at {base_url}; see {RUNTIME_LOG}")


def run(
    command: list[str],
    cwd: Path,
    env: dict[str, str],
    label: str,
    log: Any,
) -> None:
    log.write(f"\n[{label}] {' '.join(command)}\n")
    log.flush()
    completed = subprocess.run(command, cwd=cwd, env=env)
    if completed.returncode != 0:
        raise RuntimeError(f"{label} failed with exit code {completed.returncode}")


def main() -> None:
    EVIDENCE_DIR.mkdir(exist_ok=True)
    env = base_environment()

    with ephemeral_test_database() as database:
        # The context manager writes these into its own process environment;
        # child processes need them explicitly because our env was copied
        # before the ephemeral cluster existed.
        env["TEST_DATABASE_URL"] = database.test_url
        env["ADMIN_TEST_DATABASE_URL"] = database.admin_url
        env["SOFRA_TEST_DATABASE_NAME"] = "sofra_test"
        users = seed_users(database.test_url)
        catalog = seeded_catalog(database.test_url)
        backend_port = free_port()
        next_port = free_port()
        backend_url = f"http://127.0.0.1:{backend_port}"
        env["DATABASE_URL"] = database.test_url
        env["SOFRA_BACKEND_URL"] = backend_url
        env["SOFRA_E2E_PORT"] = str(next_port)
        env["SOFRA_LINKED_CUSTOMER_PASSWORD"] = PASSWORD

        payload = {
            "backend_url": backend_url,
            "next_url": f"http://127.0.0.1:{next_port}",
            "password_note": "test-only password supplied via environment",
            "customer_phone": users["customer_phone"],
            "admin_phone": users["admin_phone"],
            "admin_user_id": users["admin_user_id"],
            **catalog,
        }
        MANIFEST.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        with RUNTIME_LOG.open("w", encoding="utf-8") as log:
            uvicorn_env = env.copy()
            backend = subprocess.Popen(
                [
                    str(BACKEND_ROOT / ".venv" / "Scripts" / "python.exe"),
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(backend_port),
                ],
                cwd=BACKEND_ROOT,
                env=uvicorn_env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                wait_for_backend(backend_url, log)
                print(f"[linked] backend ready at {backend_url}", flush=True)

                run(
                    [
                        DART,
                        "run",
                        "tool/linked_e2e.dart",
                        "--phase",
                        "create",
                        "--manifest",
                        str(MANIFEST),
                    ],
                    PROJECT_ROOT / "mobile",
                    env,
                    "flutter-create",
                    log,
                )

                tokens = admin_tokens(
                    backend_url, users["admin_phone"], users["admin_mfa_secret"]
                )
                playwright_env = env.copy()
                playwright_env["SOFRA_LINKED_E2E_MANIFEST"] = str(MANIFEST)
                playwright_env["SOFRA_LINKED_ACCESS_TOKEN"] = tokens["access_token"]
                playwright_env["SOFRA_LINKED_REFRESH_TOKEN"] = tokens["refresh_token"]
                run(
                    [
                        NPX,
                        "playwright",
                        "test",
                        "tests/e2e/linked-order-journey.spec.ts",
                    ],
                    PROJECT_ROOT,
                    playwright_env,
                    "admin-transition",
                    log,
                )

                run(
                    [
                        DART,
                        "run",
                        "tool/linked_e2e.dart",
                        "--phase",
                        "verify",
                        "--manifest",
                        str(MANIFEST),
                    ],
                    PROJECT_ROOT / "mobile",
                    env,
                    "flutter-verify",
                    log,
                )

                created = json.loads(MANIFEST.read_text(encoding="utf-8"))
                with httpx.Client(
                    base_url=backend_url,
                    headers={"authorization": f"Bearer {tokens['access_token']}"},
                    timeout=15.0,
                ) as client:
                    detail = client.get(f"/admin/orders/{created['order_id']}")
                    assert detail.status_code == 200, detail.text
                    body = detail.json()
                    assert body["status"] == "accepted", body
                print(
                    "[linked] order="
                    f"{created['order_id']} status={body['status']} "
                    f"total={body['total']} events={len(body['events'])}",
                    flush=True,
                )
                print(f"[linked] manifest={MANIFEST}", flush=True)
            finally:
                backend.terminate()
                try:
                    backend.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    backend.kill()
                    backend.wait(timeout=15)


if __name__ == "__main__":
    main()
