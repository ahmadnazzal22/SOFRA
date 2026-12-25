"""Real-device end-to-end for the courier app: emulator + disposable backend.

Boots an ephemeral ``sofra_test`` PostgreSQL cluster, seeds one courier, a store
operator and two ready orders whose assignment issues a pending offer, starts
the real FastAPI app on 127.0.0.1, then runs the Flutter integration test on the
Android emulator while injecting GPS fixes through ``adb emu geo fix``.

Nothing here contacts a shared database, a live provider or production data. All
credentials are generated for this run and printed only to the local log.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.models.courier import CourierProfile  # noqa: E402
from app.models.identity import Role, User  # noqa: E402
from app.services import delivery_tracking as tracking  # noqa: E402
from app.services.password import hash_password  # noqa: E402
from tests.ephemeral_postgres import ephemeral_test_database  # noqa: E402
from tests.test_delivery_tracking import (  # noqa: E402
    _fixture,
    _order,
    _ready_order,
    _role,
    _store_member,
    _user,
)

PASSWORD = "courier-e2e-pass-2026"
COURIER_PHONE = "+962790000301"
DEVICE = os.environ.get("SOFRA_E2E_DEVICE", "emulator-5554")
FLUTTER = (
    os.environ.get("SOFRA_FLUTTER")
    or shutil.which("flutter.bat")
    or r"C:\dev\flutter-sdk\bin\flutter.bat"
)
ANDROID_HOME = Path(
    os.environ.get("ANDROID_HOME")
    or (Path(os.environ["LOCALAPPDATA"]) / "Android" / "Sdk")
)
ADB = ANDROID_HOME / "platform-tools" / "adb.exe"
APP_ID = "com.sofra.sofra_client"
EVIDENCE = PROJECT_ROOT / "EVIDENCE" / "courier-app-e2e.log"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def backend_environment() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("SOFRA_TESTING", None)
    env.update(
        SOFRA_ENVIRONMENT="test",
        SOFRA_ENABLE_TEST_CATALOG="1",
        AUTH_JWT_SIGNING_SECRET="j" * 32,
        AUTH_JWT_ALGORITHM="HS256",
        AUTH_JWT_ISSUER="sofra-courier-e2e",
        AUTH_JWT_AUDIENCE="sofra-courier-e2e-api",
        AUTH_OTP_HMAC_SECRET="o" * 32,
        AUTH_WHATSAPP_ENABLED="false",
        AUTH_SMS_ENABLED="false",
    )
    return env


def seed(database_url: str) -> dict[str, Any]:
    """Two ready orders, both offered to the courier through the real service."""
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
    engine = create_engine(
        database_url,
        connect_args={"connect_timeout": 5, "options": f"-c search_path={schema},public"},
    )
    try:
        with Session(engine) as db:
            # Roles are seeded by the application's provisioning path, not by a
            # migration; a disposable cluster starts without them.
            for key in ("customer", "courier", "admin"):
                db.execute(
                    insert(Role)
                    .values(key=key, name=key.title())
                    .on_conflict_do_nothing(index_elements=["key"])
                )
            db.commit()
            branch, item, latitude, longitude = _fixture(db)
            customer = _user(db, _role(db, "customer"))
            staff = _store_member(db, branch.store_id)
            courier_role = _role(db, "courier")
            courier = User(
                phone_e164=COURIER_PHONE,
                password_hash=hash_password(PASSWORD),
                role_id=courier_role.id,
                status="active",
                phone_verified_at=datetime.now(timezone.utc),
            )
            db.add(courier)
            db.flush()
            courier.global_role = courier_role
            # Online before the store issues anything: assignment is refused to
            # an offline courier. The app still exercises the switch itself.
            db.add(CourierProfile(user_id=courier.id, availability="online"))
            db.flush()
            orders: list[str] = []
            for _ in range(2):
                order = _order(
                    db,
                    customer,
                    branch.id,
                    item.id,
                    float(latitude),
                    float(longitude),
                )
                _ready_order(db, order, staff)
                tracking.assign_courier(db, staff, order.id, courier.id)
                orders.append(str(order.id))
            db.commit()
            return {
                "orders": orders,
                "phone": courier.phone_e164,
                "latitude": float(latitude),
                "longitude": float(longitude),
            }
    finally:
        engine.dispose()


def wait_for_backend(base_url: str, log: Any) -> None:
    deadline = time.monotonic() + 120
    with httpx.Client(timeout=2.0) as client:
        while time.monotonic() < deadline:
            try:
                if client.get(f"{base_url}/openapi.json").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.4)
    raise RuntimeError(f"Backend did not start at {base_url}; see {EVIDENCE}")


def adb(*args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(ADB), "-s", DEVICE, *args],
        capture_output=True,
        text=True,
        check=check,
    )


def grant_permissions() -> None:
    for permission in (
        "android.permission.ACCESS_FINE_LOCATION",
        "android.permission.ACCESS_COARSE_LOCATION",
    ):
        adb("shell", "pm", "grant", APP_ID, permission)
    adb("shell", "settings", "put", "secure", "location_mode", "3")


def inject_positions(stop: threading.Event, latitude: float, longitude: float) -> None:
    """A stationary fix that still changes by ~0.2 m, so the platform emits one.

    An identical coordinate is not a new location update on Android; the jitter
    keeps the provider emitting without looking like the vehicle is moving.
    """
    step = 0
    while not stop.is_set():
        jitter = 0.000002 if step % 2 == 0 else -0.000002
        adb("emu", "geo", "fix", f"{longitude + jitter:.6f}", f"{latitude:.6f}")
        step += 1
        stop.wait(2.0)


def grant_loop(stop: threading.Event) -> None:
    """Grant location while ``flutter test`` owns the install.

    The Flutter tool installs (and removes) the app itself, so a grant made
    beforehand never survives. Polling closes that window: the grant lands as
    soon as the package exists, seconds before the screen asks for a fix.
    """
    while not stop.is_set():
        for permission in (
            "android.permission.ACCESS_FINE_LOCATION",
            "android.permission.ACCESS_COARSE_LOCATION",
        ):
            adb("shell", "pm", "grant", APP_ID, permission)
        stop.wait(0.5)


def main() -> int:
    EVIDENCE.parent.mkdir(exist_ok=True)
    env = backend_environment()

    with ephemeral_test_database() as database:
        env.update(
            TEST_DATABASE_URL=database.test_url,
            DATABASE_URL=database.test_url,
            ADMIN_TEST_DATABASE_URL=database.admin_url,
            SOFRA_TEST_DATABASE_NAME="sofra_test",
        )
        # The seeding process uses the same services as the server, so its mode
        # gate reads the same environment.
        os.environ.update(
            {
                key: env[key]
                for key in (
                    "SOFRA_ENVIRONMENT",
                    "SOFRA_ENABLE_TEST_CATALOG",
                    "TEST_DATABASE_URL",
                    "DATABASE_URL",
                    "SOFRA_TEST_DATABASE_NAME",
                )
            }
        )

        seeded = seed(database.test_url)
        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        emulator_url = f"http://10.0.2.2:{port}"
        env["SOFRA_BACKEND_URL"] = base_url

        with EVIDENCE.open("w", encoding="utf-8") as log:
            log.write(f"backend={base_url} emulator_base={emulator_url}\n")
            log.write(f"orders={json.dumps(seeded['orders'])}\n")
            log.flush()
            backend = subprocess.Popen(
                [
                    str(BACKEND_ROOT / ".venv" / "Scripts" / "python.exe"),
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                ],
                cwd=BACKEND_ROOT,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            try:
                wait_for_backend(base_url, log)
                print(f"[courier-e2e] backend ready at {base_url}", flush=True)
                grant_permissions()

                stop = threading.Event()
                grants = threading.Thread(
                    target=grant_loop, args=(stop,), daemon=True
                )
                grants.start()
                injector = threading.Thread(
                    target=inject_positions,
                    args=(stop, seeded["latitude"], seeded["longitude"]),
                    daemon=True,
                )
                injector.start()
                try:
                    command = [
                        FLUTTER,
                        "test",
                        "integration_test/courier_journey_test.dart",
                        "-d",
                        DEVICE,
                        f"--dart-define=SOFRA_API_BASE_URL={emulator_url}",
                        f"--dart-define=SOFRA_E2E_COURIER_PHONE={seeded['phone']}",
                        f"--dart-define=SOFRA_E2E_PASSWORD={PASSWORD}",
                        "--dart-define=SOFRA_E2E_ORDERS="
                        + ",".join(seeded["orders"]),
                    ]
                    log.write("\n[flutter-test] " + " ".join(command) + "\n")
                    log.flush()
                    completed = subprocess.run(
                        command,
                        cwd=PROJECT_ROOT / "mobile",
                        env=env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
                finally:
                    stop.set()
                    injector.join(timeout=5)
                    grants.join(timeout=5)
                return completed.returncode
            finally:
                backend.terminate()
                try:
                    backend.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    backend.kill()
                    backend.wait(timeout=15)


if __name__ == "__main__":
    sys.exit(main())
