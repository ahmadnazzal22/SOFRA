"""Report whether this deployment satisfies the delivery-tracking live checklist.

Read-only: it never changes the gate, drops a constraint, applies a migration or
deletes a row. It answers one question — "if the owner switched
``SOFRA_DELIVERY_TRACKING`` to ``live`` right now, what would still block a real
launch?" — and exits non-zero while anything blocks.

Usage:
    python -m scripts.check_delivery_live_readiness
    python -m scripts.check_delivery_live_readiness --json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from app.core.config import get_delivery_address_tolerance_m, get_delivery_tracking_mode
from app.db.session import create_database_engine
from app.models.delivery import OrderLocationPing
from app.models.delivery_exceptions import DeliveryGpsExceptionAuthorization
from app.models.orders import Order

REQUIRED_TABLES = (
    "order_deliveries",
    "order_location_pings",
    "order_events",
    "delivery_idempotency_keys",
    "delivery_failures",
    "delivery_failure_reviews",
    "delivery_location_exceptions",
    "delivery_gps_exceptions",
    "delivery_gps_exception_authorizations",
)
TEST_ONLY_CONSTRAINT = "ck_orders_test_only"

OK = "ok"
BLOCKER = "blocker"
INFO = "info"


@dataclass(frozen=True)
class ReadinessFacts:
    gate_mode: str
    database_name: str
    database_revision: str | None
    script_head: str
    test_only_constraint: bool
    missing_tables: tuple[str, ...]
    test_orders: int
    expired_pings: int
    retention_days: int = 90
    address_tolerance_m: int | None = None
    gps_authorities: int = 1


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str


def evaluate(facts: ReadinessFacts) -> list[Check]:
    """Turn the collected facts into pass/blocker lines. Pure and testable."""
    checks: list[Check] = []

    if facts.gate_mode == "live":
        checks.append(Check("gate", OK, "SOFRA_DELIVERY_TRACKING=live"))
    else:
        checks.append(
            Check(
                "gate",
                BLOCKER,
                f"SOFRA_DELIVERY_TRACKING resolves to {facts.gate_mode!r}; "
                "a live launch needs 'live'",
            )
        )

    if facts.database_revision == facts.script_head:
        checks.append(
            Check("schema", OK, f"database is at the script head {facts.script_head}")
        )
    else:
        checks.append(
            Check(
                "schema",
                BLOCKER,
                f"database revision {facts.database_revision!r} is not the script "
                f"head {facts.script_head!r}; apply migrations before going live",
            )
        )

    if facts.test_only_constraint:
        checks.append(
            Check(
                "test_only_orders",
                BLOCKER,
                f"{TEST_ONLY_CONSTRAINT} still pins every order to a test order; "
                "lifting it is an owner decision",
            )
        )
    else:
        checks.append(Check("test_only_orders", OK, "no test-only order constraint"))

    if facts.missing_tables:
        checks.append(
            Check(
                "tables",
                BLOCKER,
                "missing tracking tables: " + ", ".join(facts.missing_tables),
            )
        )
    else:
        checks.append(Check("tables", OK, "delivery and tracking tables are present"))

    if facts.address_tolerance_m is None or facts.address_tolerance_m <= 0:
        checks.append(
            Check(
                "address_tolerance",
                BLOCKER,
                "SOFRA_DELIVERY_ADDRESS_TOLERANCE_M is unset; every hand-over "
                "would report proximity 'unknown' and the out-of-address policy "
                "could not be applied. The radius is an owner decision",
            )
        )
    else:
        checks.append(
            Check(
                "address_tolerance",
                OK,
                f"address tolerance is {facts.address_tolerance_m} m",
            )
        )

    if facts.gps_authorities <= 0:
        checks.append(
            Check(
                "gps_authority",
                BLOCKER,
                "no administrator is authorized to decide GPS exceptions; a "
                "device without a valid reading could never be relieved",
            )
        )
    else:
        checks.append(
            Check(
                "gps_authority",
                OK,
                f"{facts.gps_authorities} administrator(s) may decide GPS exceptions",
            )
        )

    if facts.test_orders > 0:
        checks.append(
            Check(
                "test_data",
                BLOCKER,
                f"{facts.test_orders} test order(s) exist in this database; live "
                "traffic must not share a database with test data",
            )
        )
    else:
        checks.append(Check("test_data", OK, "no test orders in this database"))

    checks.append(
        Check(
            "retention",
            INFO,
            f"{facts.expired_pings} ping(s) are older than the "
            f"{facts.retention_days}-day window; the cleanup schedule is an "
            "operational decision",
        )
    )
    return checks


def retention_days() -> int:
    """The window the cleanup script enforces (same env var, same default)."""
    raw = os.environ.get("LOCATION_PING_RETENTION_DAYS", "90")
    try:
        return max(0, int(raw))
    except ValueError:
        return 90


def _script_head() -> str:
    from pathlib import Path

    backend_root = Path(__file__).resolve().parents[1]
    config = Config(str(backend_root / "alembic.ini"))
    heads = ScriptDirectory.from_config(config).get_heads()
    if len(heads) != 1:
        raise RuntimeError(f"migration graph is not linear: {heads}")
    return heads[0]


def collect(session: Session) -> ReadinessFacts:
    inspector = inspect(session.get_bind())
    tables = set(inspector.get_table_names())
    revision = session.scalar(text("SELECT version_num FROM alembic_version"))
    constraints = {
        row[0]
        for row in session.execute(
            text("SELECT conname FROM pg_constraint WHERE conname = :name"),
            {"name": TEST_ONLY_CONSTRAINT},
        )
    }
    test_orders = session.scalar(
        select(func.count(Order.id)).where(Order.is_test_order.is_(True))
    )
    window_days = retention_days()
    retention_cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)
    expired = session.scalar(
        select(func.count(OrderLocationPing.id)).where(
            OrderLocationPing.received_at < retention_cutoff
        )
    )
    try:
        authorities = int(
            session.scalar(
                select(func.count()).select_from(DeliveryGpsExceptionAuthorization)
            )
            or 0
        )
    except Exception:  # pragma: no cover - table missing on an old schema
        authorities = 0
    return ReadinessFacts(
        gate_mode=get_delivery_tracking_mode(),
        address_tolerance_m=get_delivery_address_tolerance_m(),
        gps_authorities=authorities,
        database_name=str(session.scalar(text("SELECT current_database()"))),
        database_revision=str(revision) if revision is not None else None,
        script_head=_script_head(),
        test_only_constraint=TEST_ONLY_CONSTRAINT in constraints,
        missing_tables=tuple(t for t in REQUIRED_TABLES if t not in tables),
        test_orders=int(test_orders or 0),
        expired_pings=int(expired or 0),
        retention_days=window_days,
    )


def exit_code(checks: list[Check]) -> int:
    return 1 if any(check.status == BLOCKER for check in checks) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the delivery-tracking live launch prerequisites (read-only)."
    )
    parser.add_argument("--json", action="store_true", help="Machine-readable output.")
    args = parser.parse_args(argv)

    engine: Any = create_database_engine()
    try:
        with Session(engine) as session:
            facts = collect(session)
    finally:
        engine.dispose()
    checks = evaluate(facts)

    if args.json:
        print(
            json.dumps(
                {
                    "database": facts.database_name,
                    "facts": asdict(facts),
                    "checks": [asdict(check) for check in checks],
                    "ready": exit_code(checks) == 0,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"database: {facts.database_name}")
        for check in checks:
            print(f"[{check.status.upper():7}] {check.name}: {check.detail}")
        print("\nREADY for live" if exit_code(checks) == 0 else "\nBLOCKED for live")
    return exit_code(checks)


if __name__ == "__main__":  # pragma: no cover - thin CLI wrapper
    sys.exit(main())
