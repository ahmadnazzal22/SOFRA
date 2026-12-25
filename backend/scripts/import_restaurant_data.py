"""Import and inspect the prepared restaurant dataset for the SOFRA catalog.

``plan`` writes nothing and ``apply`` writes only the rows the plan creates or
updates, always for an explicit store id. ``readiness`` is read-only: it
reports, per branch, what still blocks the public catalog (unapproved brand or
branch, missing location, missing confirmed hours, inactive menu, unavailable
items) so an empty customer search has a visible cause instead of a silent one.

Examples (from ``backend``)::

    # 1. inspect what a first import would do (writes nothing)
    python scripts/import_restaurant_data.py plan --store-id <uuid> --source <menus.md>

    # 2. apply it inside one transaction
    python scripts/import_restaurant_data.py apply --store-id <uuid> --source <menus.md>

    # 3. verify idempotency: a second apply must create nothing
    python scripts/import_restaurant_data.py apply --store-id <uuid> --source <menus.md>

    # 4. why is the customer catalog empty? (read-only)
    python scripts/import_restaurant_data.py readiness --store-id <uuid>
    python scripts/import_restaurant_data.py readiness \\
        --json-out ../DATA/reports/readiness.json

The script refuses to run without ``DATABASE_URL`` and never creates a Store or
a database: a Store is an account and permission boundary, so the target store
must exist and must be chosen deliberately by an operator. It never approves a
brand or branch, never supplies a location or opening hours, and never marks an
item available; those require verified facts and an explicit human decision.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:  # pragma: no cover - import bootstrap
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db.session import create_database_engine  # noqa: E402
from app.models.stores import Store  # noqa: E402
from app.services.catalog_import.service import import_dataset  # noqa: E402
from app.services.catalog_ingestion.pipeline import build_dataset  # noqa: E402
from app.services.catalog_ingestion.plan import ImportPolicy  # noqa: E402
from app.services.catalog_publication.readiness import collect_readiness  # noqa: E402


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan", "apply", "readiness"])
    parser.add_argument(
        "--store-id",
        help="target store UUID (required for plan/apply; optional for readiness)",
    )
    parser.add_argument(
        "--source",
        help="markdown menu export to parse (required for plan/apply)",
    )
    parser.add_argument(
        "--protect-verified",
        default="true",
        choices=["true", "false"],
        help="never overwrite a record a human verified or edited (default true)",
    )
    parser.add_argument(
        "--update-prices",
        default="true",
        choices=["true", "false"],
        help="apply changed prices as future prices (default true)",
    )
    parser.add_argument(
        "--json-out",
        help="also write the JSON result to this path (readiness reports)",
    )
    return parser


def _emit(payload: dict, json_out: str | None) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    print(text)
    if json_out:
        Path(json_out).write_text(text + "\n", encoding="utf-8")


def _readiness(store_id: uuid.UUID | None, json_out: str | None) -> int:
    engine = create_database_engine()
    try:
        with Session(engine) as session:
            readiness = collect_readiness(session, store_id=store_id)
            # A report must never hold a transaction open or leave one behind.
            session.rollback()
    finally:
        engine.dispose()
    _emit(readiness.to_dict(), json_out)
    return 0


def _import(args: argparse.Namespace, store_id: uuid.UUID) -> int:
    source_path = Path(args.source or "")
    if not source_path.exists():
        print(f"source not found: {source_path}", file=sys.stderr)
        return 2

    dry_run = args.command == "plan"
    dataset = build_dataset(source_path)
    engine = create_database_engine()
    try:
        with Session(engine) as session:
            store = session.scalar(select(Store).where(Store.id == store_id))
            if store is None:
                print(f"store not found: {store_id}", file=sys.stderr)
                return 2

            outcome = import_dataset(
                session,
                dataset,
                store_id,
                policy=ImportPolicy(
                    protect_verified=args.protect_verified == "true",
                    update_prices=args.update_prices == "true",
                    dry_run=dry_run,
                ),
                dry_run=dry_run,
            )
            if dry_run:
                session.rollback()
            else:
                # One transaction for the whole import; a failure rolls back.
                session.commit()
    finally:
        engine.dispose()

    _emit(outcome.to_dict(), args.json_out)
    if not dry_run and not outcome.ok:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not os.getenv("DATABASE_URL"):
        print("DATABASE_URL is not set; refusing to run.", file=sys.stderr)
        return 2

    if args.command == "readiness":
        store_id = uuid.UUID(args.store_id) if args.store_id else None
        return _readiness(store_id, args.json_out)

    if not args.store_id:
        print(f"--store-id is required for {args.command}.", file=sys.stderr)
        return 2
    if not args.source:
        print(f"--source is required for {args.command}.", file=sys.stderr)
        return 2
    return _import(args, uuid.UUID(args.store_id))


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    raise SystemExit(main())
