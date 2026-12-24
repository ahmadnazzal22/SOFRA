"""Audit coverage for migration ``f20261123cour``.

These tests run against a throwaway cluster (``ephemeral_test_database``) so the
round trip never touches ``sofra_dev`` or any shared database. The migration is
proven to build from zero and to reverse cleanly; *applying* it to a shared
environment remains the owner's decision.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from tests.ephemeral_postgres import ephemeral_test_database

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REVISION = "f20261123cour"
PARENT_REVISION = "e20261121fin"
# The graph keeps a single head; the courier revision must stay an ancestor of
# it with exactly one child, so no sibling branch claims ``e20261121fin``.
# The head itself is not pinned by name: later migrations legitimately extend
# the chain, and pinning it made this test fail for an unrelated feature.
TRACKING_TABLES = {"order_deliveries", "order_location_pings"}


def _config() -> Config:
    return Config(str(BACKEND_ROOT / "alembic.ini"))


def _run(
    engine: Any,
    action: Callable[[Config, str], None],
    target: str,
) -> None:
    with engine.begin() as connection:
        config = _config()
        config.attributes["connection"] = connection
        action(config, target)


def _constraint_definition(engine: Any, name: str) -> str:
    with engine.connect() as connection:
        return connection.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = :name"
            ),
            {"name": name},
        ).scalar_one()


def test_revision_graph_has_one_head_and_expected_parent() -> None:
    script = ScriptDirectory.from_config(_config())
    heads = script.get_heads()
    assert len(heads) == 1, f"migration graph branched: {heads}"
    head_revision = heads[0]
    revision = script.get_revision(REVISION)
    assert revision is not None
    assert revision.down_revision == PARENT_REVISION
    # No sibling claims the same parent, i.e. the chain did not branch.
    children = [
        other.revision
        for other in script.walk_revisions()
        if other.down_revision == PARENT_REVISION
    ]
    assert children == [REVISION]
    head = script.get_revision(head_revision)
    assert head is not None
    assert head.down_revision is not None
    # The courier revision stays on the single ancestry line to the head.
    ancestry = {
        revision.revision
        for revision in script.iterate_revisions(head_revision, "base")
    }
    assert REVISION in ancestry


def test_from_zero_build_and_reversible_round_trip() -> None:
    with ephemeral_test_database() as database:
        engine = create_engine(
            database.test_url,
            connect_args={
                "connect_timeout": 5,
                "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
            },
        )
        try:
            tables = set(inspect(engine).get_table_names())
            assert TRACKING_TABLES <= tables, tables
            assert "courier" in _constraint_definition(
                engine, "ck_order_events_actor_type"
            )

            delivery_indexes = {
                index["name"]
                for index in inspect(engine).get_indexes("order_deliveries")
            }
            assert delivery_indexes >= {
                "ix_order_deliveries_courier_assigned",
                "ix_order_deliveries_state_assigned",
            }
            ping_indexes = {
                index["name"]
                for index in inspect(engine).get_indexes("order_location_pings")
            }
            assert "ix_order_location_pings_order_recorded" in ping_indexes

            foreign_keys = {
                (fk["constrained_columns"][0], fk["options"].get("ondelete"))
                for fk in inspect(engine).get_foreign_keys("order_deliveries")
            }
            assert ("order_id", "RESTRICT") in foreign_keys
            assert ("courier_id", "RESTRICT") in foreign_keys

            _run(engine, command.downgrade, PARENT_REVISION)

            tables = set(inspect(engine).get_table_names())
            assert not (TRACKING_TABLES & tables), tables
            # The pre-migration constraint is back, so the downgrade is a
            # faithful reverse rather than a partial drop.
            assert "courier" not in _constraint_definition(
                engine, "ck_order_events_actor_type"
            )

            _run(engine, command.upgrade, "head")

            tables = set(inspect(engine).get_table_names())
            assert TRACKING_TABLES <= tables, tables
            assert "courier" in _constraint_definition(
                engine, "ck_order_events_actor_type"
            )
        finally:
            engine.dispose()
