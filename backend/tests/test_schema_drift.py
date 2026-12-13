"""Schema drift guard.

The ephemeral test cluster is built by replaying the full Alembic chain, so any
difference between ``Base.metadata`` and the migrated schema is a real drift
between models and migrations. This test fails when a model change was made
without its migration (or a migration diverged from the models).
"""

from __future__ import annotations

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

import app.models  # noqa: F401 - registers every model on Base.metadata
from app.db.base import Base


@pytest.fixture(scope="module")
def drift(test_engine):
    with test_engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "compare_server_default": False},
        )
        return compare_metadata(context, Base.metadata)


# PostGIS owns this reference table and no ORM model maps it.
_IGNORED_TABLES = {"spatial_ref_sys", "geography_columns", "geometry_columns"}


def _table_name(entry) -> str | None:
    if not (isinstance(entry, tuple) and len(entry) > 1):
        return None
    target = entry[1]
    if isinstance(target, tuple):  # add_column / remove_column -> (schema, table)
        return target[-1]
    return getattr(target, "name", None)


def test_no_missing_tables_or_columns(drift) -> None:
    problems = [
        entry
        for entry in drift
        if isinstance(entry, tuple)
        and entry
        and entry[0] in {"add_table", "remove_table", "add_column", "remove_column"}
        and _table_name(entry) not in _IGNORED_TABLES
    ]
    assert problems == [], f"Models and migrations have drifted: {problems}"


def test_no_foreign_key_or_constraint_drift(drift) -> None:
    """Foreign keys and other non-table diffs must be empty too.

    The earlier version of this suite only looked at tables/columns, which hid
    a real FK drift (finance_journal_entries.reversal_of). Everything that is
    not the PostGIS-owned table or one of the documented type-comparison
    artefacts is now a failure.
    """
    problems = []
    for entry in drift:
        if isinstance(entry, tuple) and entry:
            kind = entry[0]
            ignored_table = _table_name(entry) in _IGNORED_TABLES
            if kind in {"add_table", "remove_table"} and ignored_table:
                continue
            problems.append(entry)
    assert problems == [], f"Models and migrations have drifted: {problems}"


def test_no_index_drift(drift) -> None:
    problems = [
        entry
        for entry in drift
        if isinstance(entry, tuple)
        and entry
        and entry[0] in {"add_index", "remove_index"}
    ]
    assert problems == [], f"Index drift between models and migrations: {problems}"


def test_webhook_retry_columns_and_index_match_models(test_engine) -> None:
    """The additive revision must be present with the model's nullability."""
    from sqlalchemy import inspect

    inspector = inspect(test_engine)
    columns = {
        column["name"]: column
        for column in inspector.get_columns("finance_webhook_events")
    }
    assert {
        "raw_body",
        "signature_header",
        "attempts",
        "next_attempt_at",
        "last_error",
    } <= set(columns)
    for name in ("raw_body", "signature_header", "next_attempt_at", "last_error"):
        assert columns[name]["nullable"] is True
    assert columns["attempts"]["nullable"] is False
    indexes = {item["name"] for item in inspector.get_indexes("finance_webhook_events")}
    assert {"ix_finance_webhook_retry", "ix_finance_webhook_intent"} <= indexes


def test_delivery_tracking_tables_exist(test_engine) -> None:
    from sqlalchemy import inspect

    inspector = inspect(test_engine)
    tables = set(inspector.get_table_names())
    assert "order_deliveries" in tables
    assert "order_location_pings" in tables
    delivery_columns = {
        column["name"] for column in inspector.get_columns("order_deliveries")
    }
    assert {
        "order_id",
        "courier_id",
        "state",
        "cumulative_distance_m",
        "ping_count",
        "last_latitude",
        "last_longitude",
    } <= delivery_columns
    ping_columns = {
        column["name"] for column in inspector.get_columns("order_location_pings")
    }
    assert {
        "order_id",
        "courier_id",
        "latitude",
        "longitude",
        "segment_distance_m",
        "cumulative_distance_m",
        "recorded_at",
    } <= ping_columns
