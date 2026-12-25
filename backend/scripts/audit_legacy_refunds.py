"""Read-only audit of refunds already marked ``succeeded``.

Run it against a disposable or explicitly approved, de-identified copy of the
database — never against ``sofra_dev``, a shared cluster or production. The tool
opens a session, reads, rolls back and exits; it never writes.

Typical use::

    python scripts/audit_legacy_refunds.py \
        --database-url "postgresql+psycopg://user@127.0.0.1:5432/sofra_refund_audit" \
        --confirm-database sofra_refund_audit \
        --output refund-audit.json

Exit codes: ``0`` every examined refund is locally verified, ``1`` findings need
attention (or the run was scoped and therefore incomplete), ``2`` the guardrails
refused to run or the audit could not execute, ``3`` no ``succeeded`` refund was
found — which is inconclusive, never a pass.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import NoReturn

if __package__ in (None, ""):  # allow ``python scripts/audit_legacy_refunds.py``
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.services.finance.refund_audit import (  # noqa: E402
    audit_succeeded_refunds,
    summarize,
)

# Names that must never be audited in place. The audit is read-only, but a
# shared or production database is still out of bounds for this task.
BLOCKED_DATABASE_NAMES = {
    "sofra",
    "sofra_dev",
    "sofra_prod",
    "sofra_production",
    "production",
    "prod",
    "postgres",
    "template0",
    "template1",
}


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-url",
        default=os.getenv("SOFRA_AUDIT_DATABASE_URL")
        or os.getenv("TEST_DATABASE_URL"),
        help="Read-only connection URL (default: SOFRA_AUDIT_DATABASE_URL).",
    )
    parser.add_argument(
        "--confirm-database",
        required=True,
        help="Repeat the database name to prove the target was chosen on purpose.",
    )
    parser.add_argument("--limit", type=int, default=None, help="Audit at most N rows.")
    parser.add_argument(
        "--created-before",
        default=None,
        help="Only refunds created before this ISO-8601 timestamp.",
    )
    parser.add_argument("--output", default=None, help="Write the JSON report here.")
    return parser.parse_args(argv)


def _refuse(message: str) -> NoReturn:
    print(f"Refusing to run: {message}", file=sys.stderr)
    raise SystemExit(2)


def _guard(url_text: str, confirmed: str) -> str:
    try:
        url = make_url(url_text)
    except Exception:
        _refuse("--database-url is not a valid URL.")
    name = (url.database or "").strip()
    if not name:
        _refuse("the database URL names no database.")
    if name.lower() in BLOCKED_DATABASE_NAMES or "prod" in name.lower():
        _refuse(f"'{name}' is a shared or production database.")
    if name != confirmed:
        _refuse("--confirm-database must match the URL database name.")
    return name


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if not args.database_url:
        print(
            "No database configured. Pass --database-url or set "
            "SOFRA_AUDIT_DATABASE_URL.",
            file=sys.stderr,
        )
        return 2
    name = _guard(args.database_url, args.confirm_database)
    if args.limit is not None and args.limit < 1:
        _refuse("--limit must be at least 1 row.")
    try:
        created_before = (
            datetime.fromisoformat(args.created_before)
            if args.created_before
            else None
        )
    except ValueError:
        _refuse("--created-before must be an ISO-8601 timestamp.")

    import os
    import re

    schema = (os.getenv("SOFRA_DB_SCHEMA") or "sofra_core").strip() or "sofra_core"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
        _refuse("invalid SOFRA_DB_SCHEMA")
    engine = create_engine(args.database_url, pool_pre_ping=True)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    try:
        from sqlalchemy import text

        if engine.dialect.name == "postgresql":
            session.execute(text(f'SET search_path TO "{schema}", public'))
        report = audit_succeeded_refunds(
            session, limit=args.limit, created_before=created_before
        )
    except Exception as exc:
        # A wrong database or a missing schema must not print a traceback with
        # SQL text; report the class only and exit with the refusal code.
        print(
            f"Audit could not run against '{name}': {type(exc).__name__}",
            file=sys.stderr,
        )
        return 2
    finally:
        # Strictly read-only: nothing is ever flushed or committed.
        session.rollback()
        session.close()
        engine.dispose()

    for line in summarize(report):
        print(line)
    payload = {"database": name, **report.as_dict()}
    if args.output:
        Path(args.output).write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"report written to {args.output}")
    else:
        print(json.dumps(payload, indent=2, ensure_ascii=False))

    if report.total == 0:
        print(
            "No succeeded refund was found. This is inconclusive, not a pass: "
            "confirm the snapshot actually contains historical refunds.",
            file=sys.stderr,
        )
        return 3
    return 0 if report.conclusive else 1


if __name__ == "__main__":
    raise SystemExit(main())
