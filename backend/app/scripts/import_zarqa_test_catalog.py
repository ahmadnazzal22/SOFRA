from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy.orm import Session

from app.db.session import create_test_database_engine
from app.services.catalog_source_import import parse_catalog_source
from app.services.zarqa_test_catalog import import_zarqa_test_catalog

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_SOURCE = (
    _PROJECT_ROOT / "DATA" / "قوائم_المطاعم_بدون_السعر_السابق_والموقع.md"
)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Import the source catalog as non-production Zarqa test data."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Parse only (default).")
    mode.add_argument("--apply", action="store_true", help="Write to sofra_test only.")
    parser.add_argument(
        "--replace-test-data",
        action="store_true",
        help="Update existing records tagged with this importer; never deletes rows.",
    )
    parser.add_argument("--source", type=Path, default=_DEFAULT_SOURCE)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if args.replace_test_data and not args.apply:
        print("--replace-test-data requires --apply.", file=sys.stderr)
        return 2
    source_path = args.source.resolve()
    try:
        relative_path = source_path.relative_to(_PROJECT_ROOT).as_posix()
    except ValueError:
        print("Source file must be inside the project directory.", file=sys.stderr)
        return 2
    if not source_path.is_file():
        print("Source file does not exist.", file=sys.stderr)
        return 2

    source = parse_catalog_source(
        relative_path, source_path.read_text(encoding="utf-8")
    )
    report: dict[str, object] = {
        "source_path": source.source_path,
        "source_sha256": source.source_sha256,
        "batch_id": str(source.batch_id),
        "restaurants": len(source.restaurants),
        "source_menus": len(source.menus),
        "source_items": len(source.items),
        "source_categories": 0,
        "synthetic_categories": len(source.menus),
        "items_missing_or_invalid_price": sum(
            item.price_parse_status != "parsed" for item in source.items
        ),
        "unparsed_nonempty_lines": list(source.unparsed_nonempty_lines),
        "mode": "dry_run",
        "database_write": False,
    }
    if not args.apply:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    engine = create_test_database_engine()
    try:
        with Session(engine, autoflush=False, expire_on_commit=False) as session:
            with session.begin():
                import_result = import_zarqa_test_catalog(
                    session,
                    source,
                    replace_test_data=args.replace_test_data,
                )
            report.update(
                {
                    "mode": "apply",
                    "database": "sofra_test",
                    "database_write": True,
                    "result": import_result,
                }
            )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
