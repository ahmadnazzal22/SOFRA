from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import create_test_database_engine
from app.models.catalog_sources import SourceImportBatch
from app.services.catalog_source_import import (
    PARSER_VERSION,
    ParsedSource,
    parse_catalog_source,
    persist_catalog_source,
)

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_SOURCE = _PROJECT_ROOT / "DATA" / "قوائم_المطاعم_بدون_السعر_السابق_والموقع.md"


def _report(source: ParsedSource) -> dict[str, object]:
    price_counts: dict[str, int] = {}
    review_counts: dict[str, int] = {}
    flag_counts: dict[str, int] = {}
    proposal_counts: dict[str, int] = {}
    for restaurant in source.restaurants:
        if restaurant.hours_proposal_type:
            proposal_counts[restaurant.hours_proposal_type] = (
                proposal_counts.get(restaurant.hours_proposal_type, 0) + 1
            )
    for item in source.items:
        price_counts[item.price_parse_status] = (
            price_counts.get(item.price_parse_status, 0) + 1
        )
        review_counts[item.review_status] = review_counts.get(item.review_status, 0) + 1
        for flag in item.review_flags:
            flag_counts[flag] = flag_counts.get(flag, 0) + 1
    content = source.source_content
    return {
        "source_path": source.source_path,
        "source_id": source.source_id,
        "source_sha256": source.source_sha256,
        "parser_version": PARSER_VERSION,
        "restaurants": len(source.restaurants),
        "source_menu_headings": len(source.menus),
        "source_item_records": len(source.items),
        "source_review_rows": (
            len(source.restaurants) + len(source.menus) + len(source.items)
        ),
        "source_categories": 0,
        "source_branches": 0,
        "production_catalog_rows_created": 0,
        "items_by_price_status": price_counts,
        "items_by_review_status": review_counts,
        "review_flags": flag_counts,
        "unconfirmed_hours_proposals": sum(proposal_counts.values()),
        "hours_proposals_by_heuristic_type": proposal_counts,
        "unparsed_nonempty_lines": len(source.unparsed_nonempty_lines),
        "unparsed_nonempty_line_numbers": list(source.unparsed_nonempty_lines),
        "missing_fields_by_restaurant": [
            {
                "source_line": restaurant.source_line,
                "source_name": restaurant.name,
                "missing_fields": list(restaurant.review_flags),
            }
            for restaurant in source.restaurants
        ],
        "hours_marker_matches": len(
            re.findall(r"ساعات العمل|مواعيد العمل|يفتح|مفتوح|يغلق", content)
        ),
        "time_of_day_marker_matches": len(re.findall(r"صباحاً|مساءً", content)),
        "clock_time_matches": len(
            re.findall(r"(?<!\d)(?:[01]?\d|2[0-3]):[0-5]\d(?!\d)", content)
        ),
        "coordinate_pair_matches": len(
            re.findall(
                r"[-+]?\d{1,2}\.\d{3,}\s*[,،/]\s*[-+]?\d{1,3}\.\d{3,}",
                content,
            )
        ),
        "phone_candidate_matches": len(
            re.findall(r"(?<!\d)(?:\+?962|0)7\d{8}(?!\d)", content)
        ),
        "possible_address_marker_matches": len(
            re.findall(
                r"(?<!\w)(?:عنوان|شارع|موقع\s+الفرع|حي\s+\w+)",
                content,
            )
        ),
        "source_category_headings": sum(
            line.startswith("#### ") for line in content.splitlines()
        ),
        "database_branches_in_source": 0,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Import a source catalog into non-public review staging."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Parse only (default).")
    mode.add_argument("--apply", action="store_true", help="Write to sofra_test only.")
    parser.add_argument("--source", type=Path, default=_DEFAULT_SOURCE)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    source_path = args.source.resolve()
    try:
        relative_path = source_path.relative_to(_PROJECT_ROOT).as_posix()
    except ValueError:
        print("Source file must be inside the project directory.", file=sys.stderr)
        return 2
    if not source_path.is_file():
        print("Source file does not exist.", file=sys.stderr)
        return 2

    content = source_path.read_text(encoding="utf-8")
    source = parse_catalog_source(relative_path, content)
    report = _report(source)

    if not args.apply:
        report["mode"] = "dry_run"
        report["database_write"] = False
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    engine = create_test_database_engine()
    try:
        with Session(engine, autoflush=False, expire_on_commit=False) as session:
            with session.begin():
                result = persist_catalog_source(session, source)
                batch = session.scalar(
                    select(SourceImportBatch).where(
                        SourceImportBatch.id == result.batch_id
                    )
                )
                if batch is None:
                    raise RuntimeError("The source import batch was not persisted.")
                report.update(
                    {
                        "mode": "apply",
                        "database": "sofra_test",
                        "batch_id": str(result.batch_id),
                        "inserted": result.inserted,
                        "persisted_restaurants": batch.restaurant_count,
                        "persisted_source_menus": batch.menu_count,
                        "persisted_source_items": batch.item_count,
                    }
                )
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
