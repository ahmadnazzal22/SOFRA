#!/usr/bin/env python
"""Read-only readiness probe for the refund workstream.

Prints a JSON report an operator can attach to a change ticket. It never prints a
secret: configuration is reported as set/missing, and a URL or token is never
echoed. It never writes to a database, never calls PayTabs and never starts the
scheduler.

    python scripts/refund_readiness_check.py
    python scripts/refund_readiness_check.py --database-url ... --confirm-database ...

Exit codes: 0 no blocking gap, 1 blocking gap found, 2 refused or unusable input.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Run from the backend root so ``app`` imports resolve even when invoked as
# ``python scripts/refund_readiness_check.py``.
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

BLOCKED_DATABASE_NAMES = {
    "sofra",
    "sofra_dev",
    "sofra_prod",
    "postgres",
    "template0",
    "template1",
}
SUPPORTED_REGIONS = {"jordan", "sa", "uae", "egypt", "global"}
PAYTABS_VARIABLES = (
    "PAYTABS_ENABLED",
    "PAYTABS_PROFILE_ID",
    "PAYTABS_SERVER_KEY",
    "PAYTABS_REGION",
    "PAYTABS_MODE",
)
SCHEDULER_VARIABLES = (
    "SOFRA_RECONCILIATION_SCHEDULER_ENABLED",
    "SOFRA_RECONCILIATION_INTERVAL_SECONDS",
)
EXPECTED_TABLES = (
    "finance_refunds",
    "finance_payment_intents",
    "finance_scheduler_control",
    "finance_scheduler_workers",
)
STUCK_AFTER = timedelta(minutes=30)


def _flag(name: str) -> bool:
    return (os.getenv(name) or "").strip().lower() in {"1", "true", "yes", "on"}


def _provider() -> dict[str, Any]:
    present = {
        name: bool((os.getenv(name) or "").strip()) for name in PAYTABS_VARIABLES
    }
    region = (os.getenv("PAYTABS_REGION") or "").strip().lower()
    gaps = [name for name in PAYTABS_VARIABLES if not present[name]]
    if region and region not in SUPPORTED_REGIONS:
        gaps.append("PAYTABS_REGION (not a supported value)")
    return {
        "check": "provider",
        "variables": present,
        "region_supported": region in SUPPORTED_REGIONS,
        "sandbox_credentials_present": all(
            present[name]
            for name in ("PAYTABS_PROFILE_ID", "PAYTABS_SERVER_KEY", "PAYTABS_REGION")
        ),
        "blocking": [f"missing {gap}" for gap in gaps],
        "note": "No request is sent by this probe; Sandbox stays unverified until a "
        "documented sale and refund run against Practice credentials.",
    }


def _alerts() -> dict[str, Any]:
    try:
        from app.services.finance.reconciliation_alerts import webhook_destination_state
    except Exception as exc:  # pragma: no cover - import trouble is a real finding
        return {
            "check": "alerts",
            "blocking": [f"alerts module unavailable ({type(exc).__name__})"],
        }
    state = webhook_destination_state()
    blocking: list[str] = []
    if not state.get("configured"):
        blocking.append(
            f"no alert destination configured ({state.get('variable')} is unset)"
        )
    elif not state.get("valid"):
        blocking.append("the configured alert webhook URL is not usable")
    return {
        "check": "alerts",
        "destination": state,
        "blocking": blocking,
        "note": "Operator-configured webhook; delivery is proven only against a "
        "receiver you control.",
    }


def _scheduler(database: Any) -> dict[str, Any]:
    present = {
        name: bool((os.getenv(name) or "").strip()) for name in SCHEDULER_VARIABLES
    }
    report: dict[str, Any] = {
        "check": "scheduler",
        "variables": present,
        "enabled_by_flag": _flag("SOFRA_RECONCILIATION_SCHEDULER_ENABLED"),
        "blocking": [],
    }
    if not report["enabled_by_flag"]:
        report["blocking"].append("scheduler flag is off (expected until activation)")
    if database is None:
        return report
    session = database()
    try:
        from app.services.finance import reconciliation_scheduler as scheduler

        status = scheduler.status(session=session)
        report.update(
            {
                "control_available": status["control_available"],
                "paused": status["paused"],
                "workers": len(status["workers"]),
                "compliant_workers": status["compliance"].get("ok"),
                "last_report_status": (status["last_report"] or {}).get("status"),
            }
        )
        if not status["control_available"]:
            report["blocking"].append("scheduler control row is unreadable")
        if status["paused"]:
            report["blocking"].append("scheduler is paused deployment-wide")
        if not status["workers"]:
            report["blocking"].append("no worker heartbeat recorded")
    finally:
        session.close()
    return report


def _schema() -> str:
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
        raise RuntimeError(f"Invalid SOFRA_DB_SCHEMA: {schema!r}")
    return schema


def _migrations(session: Any) -> dict[str, Any]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import text

    schema = _schema()
    config = Config(str(_backend_root() / "alembic.ini"))
    script = ScriptDirectory.from_config(config)
    heads = sorted(set(script.get_heads()))
    if session.bind.dialect.name == "postgresql":
        current = session.scalar(
            text(f'SELECT version_num FROM "{schema}".alembic_version')
        )
    else:
        # SQLite snapshots keep the Alembic revision in the default schema.
        current = session.scalar(text("SELECT version_num FROM alembic_version"))
    return {
        "check": "migrations",
        "code_heads": heads,
        "database_revision": current,
        "blocking": (
            []
            if current in heads
            else [f"database revision {current!r} is not the code head"]
        ),
    }


def _database_report(session: Any) -> dict[str, Any]:
    from sqlalchemy import func, select, text

    from app.models.finance import FinancePaymentIntent, FinanceRefund

    schema = _schema()
    now = datetime.now(timezone.utc)
    from sqlalchemy import inspect

    inspector = inspect(session.bind)
    if inspector.dialect.name == "postgresql":
        tables = set(
            session.scalars(
                text("SELECT tablename FROM pg_tables WHERE schemaname = :schema"),
                {"schema": schema},
            ).all()
        )
    else:
        # SQLite and other dialects have no pg_tables catalog; reflect the
        # connection instead so plain handoff snapshots still probe correctly.
        tables = {table.split(".")[-1] for table in inspector.get_table_names()}
    missing = [name for name in EXPECTED_TABLES if name not in tables]
    statuses = dict(
        session.execute(select(FinanceRefund.status, func.count()).group_by(
            FinanceRefund.status
        )).all()
    )
    stuck = session.scalar(
        select(func.count()).where(
            FinanceRefund.status == "processing",
            FinanceRefund.updated_at < now - STUCK_AFTER,
        )
    )
    pending_intents = session.scalar(
        select(func.count()).where(
            FinancePaymentIntent.status.in_(("pending", "processing"))
        )
    )
    return {
        "check": "database",
        "database": session.scalar(text("SELECT current_database()")),
        "missing_tables": missing,
        "refunds_by_status": {str(key): int(value) for key, value in statuses.items()},
        "refunds_processing_over_30m": int(stuck or 0),
        "payment_intents_pending": int(pending_intents or 0),
        "blocking": [f"missing table {name}" for name in missing],
    }


def _backend_root() -> Path:
    return _BACKEND_ROOT


def _guard(url_text: str, confirmed: str) -> str:
    from sqlalchemy.engine import make_url

    try:
        url = make_url(url_text)
    except Exception:
        print("Refusing to run: --database-url is not a valid URL.", file=sys.stderr)
        raise SystemExit(2)
    name = (url.database or "").strip()
    if not name:
        print("Refusing to run: the URL names no database.", file=sys.stderr)
        raise SystemExit(2)
    if name.lower() in BLOCKED_DATABASE_NAMES or "prod" in name.lower():
        print(
            f"Refusing to run: '{name}' is a shared or production database.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    if name != confirmed:
        print(
            "Refusing to run: --confirm-database must match the URL database name.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    return name


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.getenv("SOFRA_AUDIT_DATABASE_URL")
        or os.getenv("TEST_DATABASE_URL"),
    )
    parser.add_argument("--confirm-database", default=None)
    parser.add_argument("--output", default=None)
    args = parser.parse_args(argv)

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "environment": os.getenv("SOFRA_ENVIRONMENT", "unset"),
        "checks": [],
    }
    report["checks"].append(_provider())
    report["checks"].append(_alerts())

    engine = None
    if args.database_url:
        name = _guard(args.database_url, args.confirm_database or "")
        from sqlalchemy import create_engine, text
        from sqlalchemy.orm import sessionmaker

        schema = _schema()
        engine = create_engine(args.database_url, pool_pre_ping=True)
        factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
        report["checks"].append(_scheduler(factory))
        session = factory()
        try:
            if engine.dialect.name == "postgresql":
                session.execute(text(f'SET search_path TO "{schema}", public'))
            report["checks"].extend(
                [_migrations(session), _database_report(session)]
            )
        except Exception as exc:
            report["checks"].append(
                {
                    "check": "database",
                    "blocking": [f"probe failed ({type(exc).__name__})"],
                }
            )
        finally:
            session.rollback()
            session.close()
            engine.dispose()
        report["database_name"] = name
    else:
        report["checks"].append(_scheduler(None))
        report["checks"].append(
            {
                "check": "database",
                "skipped": True,
                "blocking": ["no database URL supplied; database checks skipped"],
            }
        )

    blocking = [
        item for check in report["checks"] for item in check.get("blocking", [])
    ]
    report["blocking"] = blocking
    report["ready_for_sandbox_rehearsal"] = not blocking
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        from pathlib import Path

        Path(args.output).write_text(rendered, encoding="utf-8")
        print(f"report written to {args.output}")
    else:
        print(rendered)
    return 1 if blocking else 0


if __name__ == "__main__":
    raise SystemExit(main())
