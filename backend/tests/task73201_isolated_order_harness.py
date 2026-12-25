"""Task 73201 - isolated customer order journey proof.

This harness never touches a shared database. It creates a PostgreSQL cluster in
an OS temporary directory, on a random loopback port, with a database named
``sofra_test_task73201`` that belongs only to this task. Before any write it
proves the identity of the connection (database name, server port, role).

It then:

* runs the full Alembic migration chain against that database;
* seeds the approved test-only catalog and two synthetic customers;
* starts the real FastAPI backend and the real Next.js BFF on free ports;
* drives the customer order journey through the Next.js BFF (the same routes
  the customer UI calls) into FastAPI and PostgreSQL;
* reads the persisted order, its items and its events back out of PostgreSQL;
* proves idempotency, duplicate prevention, stale-quote/stale-price rejection,
  ownership isolation and retry-after-failure.

Run:
    backend/.venv/Scripts/python.exe -m tests.task73201_isolated_order_harness
Optional:
    --playwright   run the frontend suite against the same isolated stack
    --keep         keep the cluster directory for inspection
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_ROOT.parent
sys.path.insert(0, str(BACKEND_ROOT))

from app.models.catalog import Branch, BranchItem, Category, Item, Menu  # noqa: E402
from app.models.identity import Role, User  # noqa: E402
from app.models.orders import Order, OrderEvent, OrderItem  # noqa: E402
from app.services.password import hash_password  # noqa: E402
from tests.ephemeral_postgres import BIN as _EPHEMERAL_BIN  # noqa: E402
from tests.ephemeral_postgres import INITDB_BIN, PG_CTL_BIN, _seed_test_catalog  # noqa: E402

TASK_ID = "73201"
DB_NAME = f"sofra_test_task{TASK_ID}"
PG_BIN = _EPHEMERAL_BIN
EVIDENCE_DIR = PROJECT_ROOT / "EVIDENCE"
EVIDENCE_FILE = EVIDENCE_DIR / f"task{TASK_ID}-order-journey-evidence.json"

CUSTOMER_A_PHONE = "+962790073201"
CUSTOMER_B_PHONE = "+962790073202"
CUSTOMER_PASSWORD = "task-73201-isolated-test-passphrase"

JWT_SECRET = "t" * 40
OTP_SECRET = "u" * 40
MFA_KEY = base64.urlsafe_b64encode(b"k" * 32).decode().rstrip("=")
NPM = shutil.which("npm") or "npm.cmd"
NPX = shutil.which("npx") or "npx.cmd"


@dataclass
class Check:
    name: str
    passed: bool
    detail: Any = None

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


class Harness:
    def __init__(self) -> None:
        self.checks: list[Check] = []
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.evidence: dict[str, Any] = {
            "task": TASK_ID,
            "started_at": self.started_at,
            "database": {},
            "catalog": {},
            "customers": {},
            "journey": {},
            "checks": [],
        }
        self.backend: subprocess.Popen | None = None
        self.next_server: subprocess.Popen | None = None
        self.runtime_log: Any = None

    # ---------------------------------------------------------------- helpers
    def check(self, name: str, passed: bool, detail: Any = None) -> bool:
        self.checks.append(Check(name, bool(passed), detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}")
        if detail is not None:
            print(f"        {json.dumps(detail, ensure_ascii=False, default=str)[:600]}")
        return bool(passed)

    def require(self, name: str, passed: bool, detail: Any = None) -> None:
        if not self.check(name, passed, detail):
            raise RuntimeError(f"Required check failed: {name}")

    def log(self, message: str) -> None:
        print(message, flush=True)
        if self.runtime_log is not None:
            self.runtime_log.write(message + "\n")
            self.runtime_log.flush()

    # ---------------------------------------------------------------- cluster
    @contextmanager
    def cluster(self, keep: bool = False):
        workdir = Path(
            tempfile.mkdtemp(prefix=f"sofra-task{TASK_ID}-pg-", dir=str(PROJECT_ROOT))
        )
        data = workdir / "data"
        log_path = workdir / "postgres.log"
        port = free_port()
        admin_root = f"postgresql+psycopg://postgres@127.0.0.1:{port}/postgres"
        database_url = f"postgresql+psycopg://sofra@127.0.0.1:{port}/{DB_NAME}"
        admin_url = f"postgresql+psycopg://postgres@127.0.0.1:{port}/{DB_NAME}"
        engines: list[Any] = []
        self.evidence["database"] = {
            "name": DB_NAME,
            "port": port,
            "data_dir": str(data),
            "url_role": "sofra",
        }
        try:
            run_quiet(
                [
                    str(PG_BIN / INITDB_BIN),
                    "-D",
                    str(data),
                    "-U",
                    "postgres",
                    "--auth=trust",
                    "--encoding=UTF8",
                    "--locale=C",
                    "--no-instructions",
                ]
            )
            run_quiet(
                [
                    str(PG_BIN / PG_CTL_BIN),
                    "-D",
                    str(data),
                    "-l",
                    str(log_path),
                    "-o",
                    f"-p {port} -h 127.0.0.1 -c unix_socket_directories={workdir.as_posix()}",
                    "-w",
                    "start",
                ]
            )
            admin = create_engine(admin_root, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
            with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                conn.execute(
                    text("CREATE ROLE sofra LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE")
                )
                conn.execute(text(f"CREATE DATABASE {DB_NAME} OWNER sofra"))
            admin.dispose()

            admin_db = create_engine(admin_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
            with admin_db.begin() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS postgis"))
                conn.execute(text("CREATE SCHEMA IF NOT EXISTS sofra_core"))
                conn.execute(text("ALTER SCHEMA sofra_core OWNER TO sofra"))
                server = conn.execute(
                    text(
                        "SELECT current_database(), inet_server_port(), current_user, "
                        "version()"
                    )
                ).one()
            admin_db.dispose()

            app_engine = create_engine(database_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
            engines.append(app_engine)

            # Identity is proven before anything is written.
            with app_engine.connect() as conn:
                identity = conn.execute(
                    text(
                        "SELECT current_database(), inet_server_port(), current_user, "
                        "inet_server_addr()::text"
                    )
                ).one()
            self.evidence["database"].update(
                {
                    "identity": {
                        "current_database": identity[0],
                        "inet_server_port": identity[1],
                        "current_user": identity[2],
                        "server_address": identity[3],
                    },
                    "postgres_version": server[3].split(",")[0],
                }
            )
            self.require(
                f"isolated database identity is {DB_NAME} on the task port",
                identity[0] == DB_NAME and identity[1] == port,
                {"database": identity[0], "port": identity[1]},
            )
            self.require(
                "application role is the non-superuser 'sofra'",
                identity[2] == "sofra",
                {"role": identity[2]},
            )

            alembic_config = AlembicConfig(str(BACKEND_ROOT / "alembic.ini"))
            with app_engine.begin() as connection:
                alembic_config.attributes["connection"] = connection
                alembic_command.upgrade(alembic_config, "head")
                alembic_command.current(alembic_config, check_heads=True)
            with app_engine.connect() as conn:
                head = conn.scalar(text("SELECT version_num FROM alembic_version"))
            self.require("alembic migrations reached a single head", bool(head), {"head": head})
            self.evidence["database"]["alembic_head"] = head

            _seed_test_catalog(app_engine)
            with Session(app_engine) as db:
                counts = {
                    "branches": db.scalar(select(func.count()).select_from(Branch)),
                    "items": db.scalar(select(func.count()).select_from(Item)),
                    "branch_items": db.scalar(select(func.count()).select_from(BranchItem)),
                }
            self.require(
                "approved test catalog seeded",
                counts["branches"] > 0 and counts["branch_items"] > 0,
                counts,
            )
            self.evidence["catalog"]["seed_counts"] = counts

            yield database_url, admin_url, port
        finally:
            for engine in engines:
                engine.dispose()
            if (data / "PG_VERSION").exists():
                run_quiet(
                    [str(PG_BIN / PG_CTL_BIN), "-D", str(data), "-m", "fast", "-w", "stop"]
                )
            if keep:
                self.log(f"[cluster] kept at {workdir}")
            else:
                shutil.rmtree(workdir, ignore_errors=True)

    # ---------------------------------------------------------------- servers
    def base_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.pop("SOFRA_TESTING", None)
        env.update(
            SOFRA_ENVIRONMENT="test",
            SOFRA_ENABLE_TEST_CATALOG="1",
            SOFRA_TEST_DATABASE_NAME=DB_NAME,
            AUTH_JWT_SIGNING_SECRET=JWT_SECRET,
            AUTH_JWT_ALGORITHM="HS256",
            AUTH_JWT_ISSUER="sofra-task73201",
            AUTH_JWT_AUDIENCE="sofra-task73201-api",
            AUTH_OTP_HMAC_SECRET=OTP_SECRET,
            AUTH_MFA_ENCRYPTION_KEY=MFA_KEY,
            AUTH_WHATSAPP_ENABLED="false",
            AUTH_SMS_ENABLED="false",
        )
        return env

    def start_backend(self, database_url: str, backend_port: int) -> str:
        env = self.base_env()
        env["DATABASE_URL"] = database_url
        env["TEST_DATABASE_URL"] = database_url
        base_url = f"http://127.0.0.1:{backend_port}"
        self.log(f"[backend] starting on {base_url} against {DB_NAME}")
        self.backend = subprocess.Popen(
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
            env=env,
            stdout=self.runtime_log,
            stderr=subprocess.STDOUT,
        )
        wait_for_http(f"{base_url}/openapi.json", "backend")
        return base_url

    def start_next(self, backend_url: str, next_port: int) -> str:
        env = self.base_env()
        env["SOFRA_BACKEND_URL"] = backend_url
        base_url = f"http://127.0.0.1:{next_port}"
        self.log(f"[next] starting on {base_url} -> {backend_url}")
        self.next_server = subprocess.Popen(
            [NPM, "run", "start", "--", "--port", str(next_port)],
            cwd=PROJECT_ROOT,
            env=env,
            stdout=self.runtime_log,
            stderr=subprocess.STDOUT,
            shell=False,
        )
        wait_for_http(f"{base_url}/signin", "next")
        return base_url

    def stop_servers(self) -> None:
        for name, process in (("next", self.next_server), ("backend", self.backend)):
            if process is None or process.poll() is not None:
                continue
            self.log(f"[{name}] stopping pid {process.pid}")
            # ``npm run start`` spawns node in a child process; terminating the
            # npm wrapper on Windows leaves the port held, so the whole tree is
            # stopped by PID (never by a name pattern).
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=15)


# -------------------------------------------------------------------- helpers
def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def run_quiet(args: list[str]) -> None:
    result = subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(args)}")


def wait_for_http(url: str, label: str, timeout: float = 90.0) -> None:
    deadline = time.monotonic() + timeout
    last: str = ""
    while time.monotonic() < deadline:
        try:
            response = httpx.get(url, timeout=2.0, follow_redirects=False)
            if response.status_code < 500:
                return
            last = f"HTTP {response.status_code}"
        except httpx.HTTPError as error:
            last = type(error).__name__
        time.sleep(0.4)
    raise RuntimeError(f"{label} did not become ready at {url} ({last})")


def parse_cookies(response: httpx.Response) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for header in response.headers.get_list("set-cookie"):
        pair = header.split(";", 1)[0]
        if "=" in pair:
            name, value = pair.split("=", 1)
            cookies[name.strip()] = value
    return cookies


def cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join(f"{name}={value}" for name, value in cookies.items())


def seed_customers(database_url: str) -> dict[str, Any]:
    engine = create_engine(database_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
    try:
        with Session(engine) as db:
            for key in ("customer", "courier", "admin"):
                if db.scalar(select(Role.id).where(Role.key == key)) is None:
                    db.add(Role(key=key, name=key.title()))
            db.commit()
            roles = {role.key: role for role in db.scalars(select(Role)).all()}
            now = datetime.now(timezone.utc)
            users = {}
            for label, phone in (("A", CUSTOMER_A_PHONE), ("B", CUSTOMER_B_PHONE)):
                user = User(
                    phone_e164=phone,
                    password_hash=hash_password(CUSTOMER_PASSWORD),
                    role_id=roles["customer"].id,
                    status="active",
                    phone_verified_at=now,
                )
                db.add(user)
                users[label] = user
            db.commit()
            return {
                "A": {"id": str(users["A"].id), "phone": CUSTOMER_A_PHONE},
                "B": {"id": str(users["B"].id), "phone": CUSTOMER_B_PHONE},
            }
    finally:
        engine.dispose()


def pick_orderable_catalog(database_url: str) -> dict[str, Any]:
    engine = create_engine(database_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
    try:
        with Session(engine) as db:
            rows = db.execute(
                select(
                    Branch,
                    Item,
                    BranchItem,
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
            ).all()
            if not rows:
                raise RuntimeError("The seeded catalog has no orderable test branch.")
            branch = rows[0][0]
            items = []
            for row in rows:
                if row[0].id != branch.id:
                    continue
                branch_item = row[2]
                items.append(
                    {
                        "item_id": str(row[1].id),
                        "name": row[1].name,
                        "branch_item_id": str(branch_item.id),
                        "price": str(branch_item.price),
                        "currency": branch_item.currency,
                    }
                )
            return {
                "branch_id": str(branch.id),
                "branch_name": branch.name,
                "latitude": float(rows[0][3]),
                "longitude": float(rows[0][4]),
                "items": items[:3],
            }
    finally:
        engine.dispose()


def db_order_snapshot(database_url: str, order_id: str) -> dict[str, Any] | None:
    engine = create_engine(database_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
    try:
        with Session(engine) as db:
            order = db.get(Order, order_id)
            if order is None:
                return None
            items = db.scalars(
                select(OrderItem).where(OrderItem.order_id == order.id)
            ).all()
            events = db.scalars(
                select(OrderEvent).where(OrderEvent.order_id == order.id)
            ).all()
            return {
                "id": str(order.id),
                "customer_id": str(order.customer_id),
                "branch_id": str(order.branch_id),
                "store_id": str(order.store_id),
                "status": order.status,
                "payment_status": order.payment_status,
                "currency": order.currency,
                "subtotal": str(order.subtotal),
                "delivery_fee": str(order.delivery_fee),
                "delivery_fee_source": order.delivery_fee_source,
                "discount_total": str(order.discount_total),
                "total": str(order.total),
                "delivery_address": order.delivery_address,
                "is_test_order": order.is_test_order,
                "idempotency_key": order.idempotency_key,
                "request_hash": order.request_hash,
                "created_at": order.created_at.isoformat(),
                "items": [
                    {
                        "item_id": str(item.item_id),
                        "item_name": item.item_name,
                        "quantity": item.quantity,
                        "unit_price": str(item.unit_price),
                        "currency": item.currency,
                        "line_total": str(item.line_total),
                        "discount_amount": str(item.discount_amount),
                    }
                    for item in items
                ],
                "events": [
                    {
                        "event_type": event.event_type,
                        "previous_status": event.previous_status,
                        "new_status": event.new_status,
                        "actor_type": event.actor_type,
                    }
                    for event in events
                ],
            }
    finally:
        engine.dispose()


def count_orders(database_url: str, customer_id: str | None = None) -> int:
    engine = create_engine(database_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
    try:
        with Session(engine) as db:
            query = select(func.count()).select_from(Order)
            if customer_id is not None:
                query = query.where(Order.customer_id == customer_id)
            return int(db.scalar(query) or 0)
    finally:
        engine.dispose()


def order_id_for_key(database_url: str, customer_id: str, key: str) -> str | None:
    engine = create_engine(database_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
    try:
        with Session(engine) as db:
            found = db.scalar(
                select(Order.id).where(
                    Order.customer_id == customer_id, Order.idempotency_key == key
                )
            )
            return str(found) if found else None
    finally:
        engine.dispose()


def set_branch_item_price(database_url: str, branch_item_id: str, price: Decimal) -> None:
    engine = create_engine(database_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
    try:
        with Session(engine) as db, db.begin():
            db.execute(
                text("UPDATE branch_items SET price = :price WHERE id = :id"),
                {"price": price, "id": branch_item_id},
            )
    finally:
        engine.dispose()


def branch_item_price(database_url: str, branch_item_id: str) -> Decimal:
    engine = create_engine(database_url, connect_args={
                "connect_timeout": 5,
                "options": (
                    "-c search_path="
                    + (os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core")
                    + ",public"
                ),
            })
    try:
        with Session(engine) as db:
            return db.scalar(
                text("SELECT price FROM branch_items WHERE id = :id"),
                {"id": branch_item_id},
            )
    finally:
        engine.dispose()


# ---------------------------------------------------------------------- main
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--playwright", action="store_true")
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args()

    EVIDENCE_DIR.mkdir(exist_ok=True)
    harness = Harness()
    runtime_path = EVIDENCE_DIR / f"task{TASK_ID}-order-journey-runtime.log"
    runtime = runtime_path.open("w", encoding="utf-8")
    harness.runtime_log = runtime
    exit_code = 0

    try:
        with harness.cluster(keep=args.keep) as (database_url, admin_url, cluster_port):
            customers = seed_customers(database_url)
            harness.evidence["customers"] = customers
            catalog = pick_orderable_catalog(database_url)
            harness.evidence["catalog"].update(
                {
                    "branch_id": catalog["branch_id"],
                    "branch_name": catalog["branch_name"],
                    "items": catalog["items"],
                }
            )

            backend_port = free_port()
            next_port = free_port()
            backend_url = harness.start_backend(database_url, backend_port)
            next_url = harness.start_next(backend_url, next_port)
            harness.evidence.update(
                {
                    "backend_url": backend_url,
                    "next_url": next_url,
                    "cluster_port": cluster_port,
                }
            )

            origin = {"Origin": next_url}
            client = httpx.Client(base_url=next_url, timeout=30.0, follow_redirects=False)

            # 1. Catalog through the real Next BFF -> FastAPI.
            search = client.get(
                "/api/catalog/search",
                params={
                    "browse": "true",
                    "latitude": catalog["latitude"],
                    "longitude": catalog["longitude"],
                },
                headers=origin,
            )
            harness.require(
                "catalog search answered through the Next BFF",
                search.status_code == 200,
                {"status": search.status_code, "body": search.text[:200]},
            )

            # 2. Sign in through the BFF exactly as the UI does.
            login = client.post(
                "/api/session/login",
                json={"phone": customers["A"]["phone"], "password": CUSTOMER_PASSWORD},
                headers=origin,
            )
            harness.require(
                "customer sign-in through the Next BFF",
                login.status_code == 200 and login.json().get("authenticated") is True,
                {"status": login.status_code, "body": login.text[:200]},
            )
            cookies_a = parse_cookies(login)
            harness.require(
                "BFF issued the session cookies",
                "sofra_access" in cookies_a and "sofra_refresh" in cookies_a,
                {"cookies": sorted(cookies_a)},
            )
            auth_a = {**origin, "Cookie": cookie_header(cookies_a)}

            me = client.get("/api/console/auth/me", headers=auth_a)
            harness.require(
                "session belongs to the seeded customer",
                me.status_code == 200 and me.json().get("id") == customers["A"]["id"],
                {"status": me.status_code, "body": me.text[:200]},
            )

            # 3. Quote for a real cart (two lines).
            first, second = catalog["items"][0], catalog["items"][1]
            payload = {
                "branch_id": catalog["branch_id"],
                "items": [
                    {"item_id": first["item_id"], "quantity": 2},
                    {"item_id": second["item_id"], "quantity": 1},
                ],
                "delivery_address": "عمّان - شارع المدينة المنورة - مبنى 12",
                "latitude": catalog["latitude"],
                "longitude": catalog["longitude"],
            }
            quote = client.post("/api/console/orders/quote", json=payload, headers=auth_a)
            harness.require(
                "backend quoted the cart",
                quote.status_code == 200,
                {"status": quote.status_code, "body": quote.text[:400]},
            )
            quote_body = quote.json()
            harness.evidence["journey"]["quote"] = quote_body
            quote_headers = {
                **auth_a,
                "Idempotency-Key": "task73201-order-1",
                "X-Expected-Order-Total": quote_body["total"],
                "X-Quote-Fingerprint": quote_body["quote_fingerprint"],
                "X-Quote-Expires-At": quote_body["expires_at"],
            }

            # 4. Create the order through the BFF.
            created = client.post("/api/console/orders", json=payload, headers=quote_headers)
            harness.require(
                "order created through Next BFF -> FastAPI -> PostgreSQL",
                created.status_code == 201,
                {"status": created.status_code, "body": created.text[:600]},
            )
            order = created.json()
            order_id = order["id"]
            harness.evidence["journey"]["order"] = order

            snapshot = db_order_snapshot(database_url, order_id)
            harness.require(
                "order row persisted in the isolated database",
                snapshot is not None,
                {"order_id": order_id},
            )
            assert snapshot is not None
            harness.evidence["journey"]["db_order"] = snapshot

            harness.require(
                "order is owned by the signed-in customer",
                snapshot["customer_id"] == customers["A"]["id"],
                {"customer_id": snapshot["customer_id"]},
            )
            harness.require(
                "order is a test order in pending/unpaid state",
                snapshot["is_test_order"]
                and snapshot["status"] == "pending"
                and snapshot["payment_status"] == "unpaid",
                {
                    "is_test_order": snapshot["is_test_order"],
                    "status": snapshot["status"],
                    "payment_status": snapshot["payment_status"],
                },
            )
            expected_subtotal = Decimal("0")
            expected_items = {first["item_id"]: first, second["item_id"]: second}
            for line in snapshot["items"]:
                harness.require(
                    f"persisted line {line['item_name']} uses the catalog price",
                    Decimal(line["unit_price"]) == Decimal(expected_items[line["item_id"]]["price"]),
                    {
                        "unit_price": line["unit_price"],
                        "catalog_price": expected_items[line["item_id"]]["price"],
                    },
                )
                harness.require(
                    f"persisted line {line['item_name']} total = price x quantity",
                    Decimal(line["line_total"])
                    == Decimal(line["unit_price"]) * line["quantity"],
                    {
                        "line_total": line["line_total"],
                        "quantity": line["quantity"],
                    },
                )
                expected_subtotal += Decimal(line["line_total"])
            harness.require(
                "persisted subtotal equals the sum of persisted lines",
                Decimal(snapshot["subtotal"]) == expected_subtotal,
                {"subtotal": snapshot["subtotal"], "sum": str(expected_subtotal)},
            )
            harness.require(
                "persisted total = subtotal + delivery fee - discounts",
                Decimal(snapshot["total"])
                == Decimal(snapshot["subtotal"])
                + Decimal(snapshot["delivery_fee"])
                - Decimal(snapshot["discount_total"]),
                {
                    "total": snapshot["total"],
                    "subtotal": snapshot["subtotal"],
                    "delivery_fee": snapshot["delivery_fee"],
                    "discount_total": snapshot["discount_total"],
                },
            )
            harness.require(
                "creation event recorded with the customer actor",
                any(
                    event["event_type"] == "status_transition"
                    and event["new_status"] == "pending"
                    and event["actor_type"] == "customer"
                    for event in snapshot["events"]
                ),
                snapshot["events"],
            )
            harness.require(
                "order total matches the quote",
                Decimal(snapshot["total"]) == Decimal(quote_body["total"]),
                {"quote_total": quote_body["total"], "order_total": snapshot["total"]},
            )
            harness.require(
                "customer order list reads the persisted order",
                client.get("/api/console/orders", headers=auth_a).json()[0]["id"] == order_id,
                None,
            )

            # 5. Idempotency: identical replay returns the same row.
            replay = client.post("/api/console/orders", json=payload, headers=quote_headers)
            harness.require(
                "replaying the same Idempotency-Key returns the same order",
                replay.status_code == 201 and replay.json().get("id") == order_id,
                {"status": replay.status_code, "id": replay.json().get("id")},
            )
            harness.require(
                "replay did not create a second row",
                count_orders(database_url, customers["A"]["id"]) == 1,
                {"orders": count_orders(database_url, customers["A"]["id"])},
            )

            # 6. Same key, different payload is refused.
            mutated = json.loads(json.dumps(payload))
            mutated["items"][0]["quantity"] = 9
            conflict = client.post(
                "/api/console/orders", json=mutated, headers=quote_headers
            )
            harness.require(
                "the same key with a different request is rejected",
                conflict.status_code == 409,
                {"status": conflict.status_code, "body": conflict.text[:300]},
            )
            harness.require(
                "the conflicting request created no order",
                count_orders(database_url, customers["A"]["id"]) == 1,
                None,
            )

            # 7. Concurrent double-submit with one key creates exactly one order.
            concurrent_payload = json.loads(json.dumps(payload))
            concurrent_payload["items"] = [
                {"item_id": first["item_id"], "quantity": 1}
            ]
            concurrent_quote = client.post(
                "/api/console/orders/quote", json=concurrent_payload, headers=auth_a
            )
            harness.require(
                "quote for the concurrent order",
                concurrent_quote.status_code == 200,
                concurrent_quote.text[:300],
            )
            cq = concurrent_quote.json()
            concurrent_headers = {
                **auth_a,
                "Idempotency-Key": "task73201-order-2",
                "X-Expected-Order-Total": cq["total"],
                "X-Quote-Fingerprint": cq["quote_fingerprint"],
                "X-Quote-Expires-At": cq["expires_at"],
            }
            results: list[httpx.Response] = []
            lock = threading.Lock()

            def submit() -> None:
                with httpx.Client(
                    base_url=next_url, timeout=30.0, follow_redirects=False
                ) as worker:
                    response = worker.post(
                        "/api/console/orders",
                        json=concurrent_payload,
                        headers=concurrent_headers,
                    )
                    with lock:
                        results.append(response)

            with ThreadPoolExecutor(max_workers=2) as pool:
                list(pool.map(lambda _: submit(), range(2)))
            statuses = sorted(result.status_code for result in results)
            ids = {result.json().get("id") for result in results if result.status_code < 300}
            harness.require(
                "two simultaneous submissions with one key both succeed",
                statuses == [201, 201],
                {"statuses": statuses},
            )
            harness.require(
                "both concurrent responses name one order",
                len(ids) == 1,
                {"ids": sorted(str(item) for item in ids)},
            )
            harness.require(
                "concurrent double-submit created exactly one additional order",
                count_orders(database_url, customers["A"]["id"]) == 2,
                {"orders": count_orders(database_url, customers["A"]["id"])},
            )
            order_two_id = next(iter(ids))

            # 8. Ownership: customer B cannot read customer A's order.
            login_b = client.post(
                "/api/session/login",
                json={"phone": customers["B"]["phone"], "password": CUSTOMER_PASSWORD},
                headers=origin,
            )
            harness.require(
                "second customer signs in",
                login_b.status_code == 200,
                login_b.text[:200],
            )
            cookies_b = parse_cookies(login_b)
            auth_b = {**origin, "Cookie": cookie_header(cookies_b)}
            foreign = client.get(f"/api/console/orders/{order_id}", headers=auth_b)
            harness.require(
                "another customer cannot read the order",
                foreign.status_code == 404,
                {"status": foreign.status_code},
            )
            harness.require(
                "another customer's order list is empty",
                client.get("/api/console/orders", headers=auth_b).json() == [],
                None,
            )

            # 9. Stale quote total is refused, then a corrected retry succeeds.
            stale_quote = client.post(
                "/api/console/orders/quote", json=payload, headers=auth_a
            ).json()
            stale_total = Decimal(stale_quote["total"]) + Decimal("1.000")
            stale_headers = {
                **auth_a,
                "Idempotency-Key": "task73201-order-3",
                "X-Expected-Order-Total": str(stale_total),
                "X-Quote-Fingerprint": stale_quote["quote_fingerprint"],
                "X-Quote-Expires-At": stale_quote["expires_at"],
            }
            stale = client.post("/api/console/orders", json=payload, headers=stale_headers)
            harness.require(
                "a stale expected total is rejected",
                stale.status_code == 409,
                {"status": stale.status_code, "body": stale.text[:300]},
            )
            harness.require(
                "the rejected stale total wrote no order",
                order_id_for_key(
                    database_url, customers["A"]["id"], "task73201-order-3"
                )
                is None,
                None,
            )
            retry = client.post(
                "/api/console/orders",
                json=payload,
                headers={**stale_headers, "X-Expected-Order-Total": stale_quote["total"]},
            )
            harness.require(
                "retrying the same key with the correct total succeeds",
                retry.status_code == 201,
                {"status": retry.status_code, "body": retry.text[:300]},
            )
            order_three_id = retry.json()["id"]

            # 10. Tampered quote fingerprint is refused.
            fp_quote = client.post(
                "/api/console/orders/quote", json=payload, headers=auth_a
            ).json()
            tampered = client.post(
                "/api/console/orders",
                json=payload,
                headers={
                    **auth_a,
                    "Idempotency-Key": "task73201-order-4",
                    "X-Expected-Order-Total": fp_quote["total"],
                    "X-Quote-Fingerprint": "0" * 64,
                    "X-Quote-Expires-At": fp_quote["expires_at"],
                },
            )
            harness.require(
                "a tampered quote fingerprint is rejected",
                tampered.status_code == 409,
                {"status": tampered.status_code, "body": tampered.text[:300]},
            )

            # 11. Expired quote is refused.
            expired = client.post(
                "/api/console/orders",
                json=payload,
                headers={
                    **auth_a,
                    "Idempotency-Key": "task73201-order-5",
                    "X-Expected-Order-Total": fp_quote["total"],
                    "X-Quote-Fingerprint": fp_quote["quote_fingerprint"],
                    "X-Quote-Expires-At": "2020-01-01T00:00:00Z",
                },
            )
            harness.require(
                "an expired quote is rejected",
                expired.status_code == 409,
                {"status": expired.status_code, "body": expired.text[:300]},
            )

            # 12. A price change between quote and confirmation is refused.
            price_quote = client.post(
                "/api/console/orders/quote", json=payload, headers=auth_a
            ).json()
            original_price = branch_item_price(database_url, first["branch_item_id"])
            set_branch_item_price(
                database_url, first["branch_item_id"], original_price + Decimal("5.000")
            )
            try:
                price_headers = {
                    **auth_a,
                    "Idempotency-Key": "task73201-order-6",
                    "X-Expected-Order-Total": price_quote["total"],
                    "X-Quote-Fingerprint": price_quote["quote_fingerprint"],
                    "X-Quote-Expires-At": price_quote["expires_at"],
                }
                stale_price = client.post(
                    "/api/console/orders", json=payload, headers=price_headers
                )
                harness.require(
                    "a catalog price change invalidates the old quote",
                    stale_price.status_code == 409,
                    {"status": stale_price.status_code, "body": stale_price.text[:300]},
                )
                harness.require(
                    "the stale-price attempt wrote no order",
                    order_id_for_key(
                        database_url, customers["A"]["id"], "task73201-order-6"
                    )
                    is None,
                    None,
                )
            finally:
                set_branch_item_price(database_url, first["branch_item_id"], original_price)
            restored = client.post(
                "/api/console/orders", json=payload, headers=price_headers
            )
            harness.require(
                "after the price is restored the same key succeeds",
                restored.status_code == 201,
                {"status": restored.status_code, "body": restored.text[:300]},
            )

            # 13. Cancellation writes the state and its event.
            cancel = client.post(
                f"/api/console/orders/{order_two_id}/cancel",
                json={"reason": "تغيّر الطلب قبل القبول"},
                headers=auth_a,
            )
            harness.require(
                "pending order cancelled through the BFF",
                cancel.status_code == 200 and cancel.json().get("status") == "cancelled",
                {"status": cancel.status_code, "body": cancel.text[:300]},
            )
            cancelled_snapshot = db_order_snapshot(database_url, order_two_id)
            assert cancelled_snapshot is not None
            harness.require(
                "cancellation persisted in PostgreSQL",
                cancelled_snapshot["status"] == "cancelled"
                and any(
                    event["new_status"] == "cancelled"
                    for event in cancelled_snapshot["events"]
                ),
                {
                    "status": cancelled_snapshot["status"],
                    "events": cancelled_snapshot["events"],
                },
            )
            harness.require(
                "cancelled order cannot be cancelled twice",
                client.post(
                    f"/api/console/orders/{order_two_id}/cancel",
                    json={"reason": "مرة ثانية"},
                    headers=auth_a,
                ).status_code
                == 409,
                None,
            )

            # 14. Final counts: exactly four orders for A, none for B.
            final_a = count_orders(database_url, customers["A"]["id"])
            final_b = count_orders(database_url, customers["B"]["id"])
            harness.require(
                "exactly four orders exist for customer A",
                final_a == 4,
                {"orders": final_a},
            )
            harness.require(
                "customer B owns no orders",
                final_b == 0,
                {"orders": final_b},
            )
            harness.evidence["journey"]["order_ids"] = [
                order_id,
                order_two_id,
                order_three_id,
            ]
            harness.evidence["journey"]["final_order_counts"] = {
                "A": final_a,
                "B": final_b,
            }

            # 15. Google OAuth production path, without inventing credentials.
            google_start = client.get("/api/auth/google/start", headers=origin)
            harness.evidence["google_oauth"] = {
                "status": google_start.status_code,
                "location": google_start.headers.get("location"),
            }

            if args.playwright:
                # The suite targets the already-running isolated Next server, so
                # Playwright must not start (or replace) one of its own.
                env = harness.base_env()
                env.update(
                    SOFRA_BASE_URL=next_url,
                    SOFRA_E2E_PORT=str(next_port),
                    SOFRA_TEST_PHONE=customers["A"]["phone"],
                    SOFRA_TEST_PASSWORD=CUSTOMER_PASSWORD,
                )
                harness.log("[playwright] running the frontend suite against the isolated stack")
                completed = subprocess.run(
                    [NPX, "playwright", "test", "--reporter=list"],
                    cwd=PROJECT_ROOT,
                    env=env,
                    stdout=harness.runtime_log,
                    stderr=subprocess.STDOUT,
                )
                harness.evidence["playwright"] = {"exit_code": completed.returncode}
    except Exception as error:  # noqa: BLE001 - the report needs the failure
        exit_code = 1
        harness.log(f"[harness] FAILED: {type(error).__name__}: {error}")
    finally:
        harness.stop_servers()
        harness.finished_at = datetime.now(timezone.utc).isoformat()
        harness.evidence["finished_at"] = harness.finished_at
        harness.evidence["checks"] = [item.as_dict() for item in harness.checks]
        harness.evidence["passed"] = all(item.passed for item in harness.checks) and exit_code == 0
        EVIDENCE_FILE.write_text(
            json.dumps(harness.evidence, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )
        runtime.close()

    passed = sum(1 for item in harness.checks if item.passed)
    failed = len(harness.checks) - passed
    print(f"\nChecks: {passed} passed, {failed} failed")
    print(f"Evidence: {EVIDENCE_FILE}")
    print(f"Runtime log: {runtime_path}")
    if failed or exit_code:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
