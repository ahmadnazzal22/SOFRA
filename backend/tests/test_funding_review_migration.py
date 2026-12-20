"""Static safety checks for the funding / loyalty-review Alembic revision.

The revision is never applied to a shared database by these tests; they only
inspect the migration module and its source text.
"""

from __future__ import annotations

import runpy
from pathlib import Path

MIGRATION = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "n20261127_funding_loyalty_review.py"
)


def _migration() -> dict[str, object]:
    return runpy.run_path(str(MIGRATION))


def test_revision_is_an_additive_single_head() -> None:
    migration = _migration()
    assert migration["revision"] == "n20261127fundingreview"
    assert migration["down_revision"] == "m20261126schedulercontrol"
    assert set(migration["_FUNDING_COLUMNS"]) == {
        "funding_source",
        "sofra_funding_percent",
        "restaurant_funding_percent",
    }


def test_legacy_unfunded_delivery_rows_remain_possible() -> None:
    migration = _migration()
    constraints = dict(migration["_FUNDING_CONSTRAINTS"])
    assert constraints["ck_promotions_funding_shape"] == (
        "funding_source IS NULL OR promotion_type IN "
        "('free_delivery', 'delivery_percent', 'delivery_fixed')"
    )
    assert "restaurant_funding_percent > 0" in constraints[
        "ck_promotions_funding_shared_positive"
    ]


def test_review_tables_are_pending_and_append_only() -> None:
    source = MIGRATION.read_text(encoding="utf-8")
    assert "status = 'pending'" in source
    assert "event_type = 'opened'" in source
    assert "trg_loyalty_review_cases_append_only" in source
    assert "trg_loyalty_review_events_append_only" in source
    assert "trg_loyalty_review_cases_no_truncate" in source
    assert "trg_loyalty_review_events_no_truncate" in source


def test_migration_does_not_backfill_or_rewrite_existing_rows() -> None:
    source = MIGRATION.read_text(encoding="utf-8")
    assert "UPDATE promotions" not in source
    assert "INSERT INTO promotions" not in source
    assert "server_default=\"pending\"" in source
