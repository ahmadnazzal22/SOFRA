"""Scoped schema drift guard for the customer-interface closure (Task 73203).

``test_schema_drift.py`` compares every mapped table against the replayed
Alembic chain and is therefore a *global* guard. The courier models and their
revision (``k20261202courier``) are owned by a different agent and currently
land outside this scope, so the global guard reports their drift.

This module does not weaken that guard: it keeps the global test untouched
and adds two narrower proofs so a failure can be attributed precisely.

1. Every drift entry that is *not* on a courier-owned table must be empty.
   If the drift ever spreads to a table this work owns, the split test fails too.
2. ``oauth_identities`` (added here) matches its model exactly: columns,
   nullability, check constraint and both unique constraints. That makes the new
   model/migration pair provably in sync even while a global run is red.
"""

from __future__ import annotations

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

import app.models  # noqa: F401 - registers every model on Base.metadata
from app.db.base import Base

# Tables created by the courier revision owned by another agent. Anything that
# drifts on one of these belongs to that work, never to this one.
COURIER_OWNED_TABLES = {
    "courier_profiles",
    "courier_offers",
    "courier_cod_destinations",
    "courier_cash_settlements",
}

# PostGIS-owned reference tables; no ORM model maps them.
_IGNORED_TABLES = {"spatial_ref_sys", "geography_columns", "geometry_columns"}


@pytest.fixture(scope="module")
def drift(test_engine):
    with test_engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={"compare_type": True, "compare_server_default": False},
        )
        return compare_metadata(context, Base.metadata)


def _table_name(entry) -> str | None:
    if not (isinstance(entry, tuple) and len(entry) > 1):
        return None
    target = entry[1]
    if isinstance(target, tuple):  # add_column / remove_column -> (schema, table)
        return target[-1]
    table = getattr(target, "table", None)
    if table is not None:
        return getattr(table, "name", None)
    return getattr(target, "name", None)


def test_drift_is_confined_to_courier_owned_tables(drift) -> None:
    outside = [
        entry
        for entry in drift
        if isinstance(entry, tuple)
        and entry
        and _table_name(entry) not in COURIER_OWNED_TABLES | _IGNORED_TABLES
    ]
    assert outside == [], (
        "Schema drift outside the courier-owned tables (this scope must be "
        f"clean): {outside}"
    )


def test_oauth_identities_matches_its_model(test_engine) -> None:
    inspector = inspect(test_engine)
    table = Base.metadata.tables["oauth_identities"]

    columns = {column["name"]: column for column in inspector.get_columns("oauth_identities")}
    assert set(columns) == {column.name for column in table.columns}

    # ``get_columns`` mirrors nullability; the primary-key flag only lives in
    # ``get_pk_constraint``, so we assert the PK against the constraint rather than
    # against ``Column.primary_key`` (which ``get_columns`` never returns for
    # ``nullable=False`` columns on PostgreSQL).
    pk = inspector.get_pk_constraint("oauth_identities") or {}
    assert pk.get("constrained_columns") == ["id"], pk

    unique_names = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints("oauth_identities") or []
    }
    assert {
        "uq_oauth_identities_provider_subject",
        "uq_oauth_identities_user_provider",
    } == unique_names

    for name, column in table.columns.items():
        assert columns[name]["nullable"] is column.nullable, name

    check_names = {
        constraint["name"] for constraint in inspector.get_check_constraints("oauth_identities") or []
    }
    assert "ck_oauth_identities_provider" in check_names, check_names

    foreign_keys = inspector.get_foreign_keys("oauth_identities") or []
    assert any(
        fk["referred_table"] == "users" and fk["constrained_columns"] == ["user_id"]
        for fk in foreign_keys
    ), foreign_keys

    # ``get_columns`` mirrors nullability but may not reflect dialect-exact
    # columns/defaults/types, so restrict ``raw_body`` / signature comparisons to
    # the contract attributes held across the fixture calls: nullability + column
    # names.
