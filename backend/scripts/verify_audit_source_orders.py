"""Pre-export gate: prove every order in an approved copy is a test order.

The historical audit copy only loads into SOFRA's migrated schema, which forces
``orders.is_test_order = true``. A snapshot restored from an older schema, or one
loaded with replication triggers disabled, may not. This check answers one
question before an export: *does the source contain any non-test order?*

It is deliberately independent of the export pipeline (its own guard, its own
read-only session) so it can be run and evidenced on its own. It prints counts
only — never an order id, a customer value or a row sample.

Exit codes: ``0`` all orders are test orders, ``1`` at least one is not,
``2`` a guardrail refused or the check could not run, ``3`` the table is empty
(which is inconclusive, never a pass).

Example::

    python scripts/verify_audit_source_orders.py \
        --source-url "$SOFRA_AUDIT_SOURCE_URL" \
        --confirm-source-database sofra_audit_snapshot \
        --output order-gate.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import NoReturn

if __package__ in (None, ""):  # allow ``python scripts/verify_audit_source_orders.py``
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

BLOCKED_DATABASES = {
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
BLOCKED_ENVIRONMENTS = {"production", "prod"}


def _refuse(message: str) -> NoReturn:
    print(f"Refusing to run: {message}", file=sys.stderr)
    raise SystemExit(2)


def _guard(url_text: str, confirmed: str) -> str:
    if os.getenv("SOFRA_ENVIRONMENT", "").strip().lower() in BLOCKED_ENVIRONMENTS:
        _refuse("SOFRA_ENVIRONMENT declares a production environment.")
    try:
        url = make_url(url_text)
    except Exception:
        _refuse("--source-url is not a valid database URL.")
    name = (url.database or "").strip()
    if not name:
        _refuse("the source URL names no database.")
    lowered = name.lower()
    if lowered in BLOCKED_DATABASES or "prod" in lowered or "dev" in lowered:
        _refuse(f"'{name}' is a shared, dev or production database.")
    if name != confirmed:
        _refuse("--confirm-source-database must match the source database name.")
    return name


def _schema() -> str:
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core").strip() or "sofra_core"
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", schema):
        raise RuntimeError(f"Invalid SOFRA_DB_SCHEMA: {schema!r}")
    return schema


def check(url_text: str) -> dict[str, object]:
    """Count orders and non-test orders on a read-only session."""
    schema = _schema()
    engine = create_engine(url_text, pool_pre_ping=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            conn.execute(text(f'SET LOCAL search_path TO "{schema}"'))
            exists = conn.scalar(
                text("SELECT to_regclass(:name)"),
                {"name": f"{schema}.orders"},
            )
            if exists is None:
                raise RuntimeError(f"the source has no {schema}.orders table")
            total = int(
                conn.scalar(text(f'SELECT count(*) FROM "{schema}".orders')) or 0
            )
            non_test = int(
                conn.scalar(
                    text(
                        f'SELECT count(*) FROM "{schema}".orders '
                        "WHERE is_test_order IS NOT TRUE"
                    )
                )
                or 0
            )
            nulls = int(
                conn.scalar(
                    text(
                        f'SELECT count(*) FROM "{schema}".orders '
                        "WHERE is_test_order IS NULL"
                    )
                )
                or 0
            )
            conn.rollback()
    finally:
        engine.dispose()
    return {
        "orders": total,
        "non_test_orders": non_test,
        "null_flag_orders": nulls,
        "check": "orders.is_test_order",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-url",
        default=os.getenv("SOFRA_AUDIT_SOURCE_URL"),
        help="Read-only URL of the approved copy (default: SOFRA_AUDIT_SOURCE_URL).",
    )
    parser.add_argument("--confirm-source-database", required=True)
    parser.add_argument("--output", default=None, help="Write the JSON result here.")
    args = parser.parse_args(argv)

    if not args.source_url:
        _refuse(
            "no source configured; pass --source-url or set "
            "SOFRA_AUDIT_SOURCE_URL."
        )
    name = _guard(args.source_url, args.confirm_source_database)
    try:
        result = check(args.source_url)
    except SystemExit:
        raise
    except Exception as exc:
        # Never echo SQL or a row: the class name is enough to diagnose.
        print(
            f"Order gate could not run on '{name}': {type(exc).__name__}",
            file=sys.stderr,
        )
        return 2

    result["database"] = name
    payload = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        Path(args.output).write_text(payload + "\n", encoding="utf-8")
        print(f"result written to {args.output}")
    print(payload)

    total = int(result["orders"])  # type: ignore[arg-type]
    bad = int(result["non_test_orders"])  # type: ignore[arg-type]
    if total == 0:
        print(
            "No order was found. This is inconclusive, not a pass: confirm the "
            "snapshot actually contains the historical orders.",
            file=sys.stderr,
        )
        return 3
    if bad:
        print(
            f"{bad} order(s) are not test orders; the copy cannot be loaded into "
            "the current migrated schema.",
            file=sys.stderr,
        )
        return 1
    print(f"PASS: all {total} order(s) are test orders.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
