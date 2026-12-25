"""Apply, revert and re-apply the scheduler-control migration on a temporary DB.

This uses the disposable PostgreSQL cluster harness (``sofra_test`` inside an OS
temporary directory on a random loopback port). No shared database is contacted
and the cluster is destroyed at the end of the module.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from tests.ephemeral_postgres import ephemeral_test_database

ROOT = Path(__file__).resolve().parents[2]
PARENT = "l20261126financecustody"


def _head() -> str:
    """The chain's single head.

    Resolved from the script directory rather than pinned by name: later
    migrations legitimately extend the chain, and a pinned head made this
    module fail for an unrelated feature instead of for a migration defect.
    """
    heads = ScriptDirectory.from_config(Config(str(ROOT / "alembic.ini"))).get_heads()
    assert len(heads) == 1, f"migration graph branched: {heads}"
    return heads[0]


HEAD = _head()

EXPECTED_CONTROL_COLUMNS = {
    "key",
    "state",
    "state_version",
    "reason",
    "updated_by",
    "updated_at",
}
EXPECTED_WORKER_COLUMNS = {
    "worker_id",
    "hostname",
    "pid",
    "started_at",
    "heartbeat_at",
    "state",
    "observed_version",
    "last_run_at",
    "last_run_status",
    "last_run_duration_ms",
    "consecutive_failures",
}


@pytest.fixture(scope="module")
def disposable_cluster():
    try:
        with ephemeral_test_database() as database:
            yield database
    except RuntimeError as error:  # PostgreSQL binaries unavailable
        pytest.skip(str(error))


def _tables(engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def _migrate(config: Config, engine, direction: str, target: str) -> None:
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        if direction == "upgrade":
            command.upgrade(config, target)
        else:
            command.downgrade(config, target)


def test_control_migration_applies_and_matches_its_models(disposable_cluster) -> None:
    """The harness migrated the chain; assert the revision's actual objects."""
    engine = create_engine(
        disposable_cluster.test_url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
        },
    )
    try:
        tables = _tables(engine)
        assert {"finance_scheduler_control", "finance_scheduler_workers"} <= tables
        assert "alembic_version" in tables

        with engine.connect() as connection:
            version = connection.scalar(text("SELECT version_num FROM alembic_version"))
        assert version == HEAD

        inspector = inspect(engine)
        control_columns = {
            column["name"]: column
            for column in inspector.get_columns("finance_scheduler_control")
        }
        assert set(control_columns) == EXPECTED_CONTROL_COLUMNS
        assert control_columns["state_version"]["nullable"] is False
        assert control_columns["state"]["nullable"] is False
        assert control_columns["reason"]["nullable"] is True
        assert control_columns["updated_at"]["nullable"] is False

        worker_columns = {
            column["name"]: column
            for column in inspector.get_columns("finance_scheduler_workers")
        }
        assert set(worker_columns) == EXPECTED_WORKER_COLUMNS
        assert worker_columns["worker_id"]["nullable"] is False
        assert worker_columns["consecutive_failures"]["nullable"] is False
        assert worker_columns["last_run_at"]["nullable"] is True

        primary_keys = {
            inspector.get_pk_constraint("finance_scheduler_control")["name"],
            inspector.get_pk_constraint("finance_scheduler_workers")["name"],
        }
        assert None not in primary_keys  # both tables declare a primary key

        control_checks = {
            item["name"]
            for item in inspector.get_check_constraints("finance_scheduler_control")
        }
        assert {"ck_finance_scheduler_state", "ck_finance_scheduler_version"} <= (
            control_checks
        )
        worker_checks = {
            item["name"]
            for item in inspector.get_check_constraints("finance_scheduler_workers")
        }
        assert "ck_finance_scheduler_worker_state" in worker_checks

        indexes = {
            item["name"]: item
            for item in inspector.get_indexes("finance_scheduler_workers")
        }
        assert "ix_finance_scheduler_worker_heartbeat" in indexes
        assert indexes["ix_finance_scheduler_worker_heartbeat"]["column_names"] == [
            "heartbeat_at"
        ]

        # The constraint really is enforced, not just declared.
        with engine.begin() as connection:
            with pytest.raises(Exception):
                connection.execute(
                    text(
                        "INSERT INTO finance_scheduler_control "
                        "(key, state, state_version, updated_by) "
                        "VALUES ('bad-state', 'crashed', 1, 'test')"
                    )
                )
    finally:
        engine.dispose()


def test_paused_state_blocks_the_downgrade_and_nothing_is_destroyed(
    disposable_cluster,
) -> None:
    """A persisted pause must not be silently dropped by a rollback."""
    engine = create_engine(
        disposable_cluster.test_url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
        },
    )
    config = Config(str(ROOT / "alembic.ini"))
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO finance_scheduler_control "
                    "(key, state, state_version, updated_by) "
                    "VALUES ('reconciliation_scheduler', 'paused', 2, 'test')"
                )
            )

        with pytest.raises(RuntimeError) as error:
            _migrate(config, engine, "downgrade", PARENT)
        assert "persisted scheduler pause" in str(error.value)
        assert {"finance_scheduler_control", "finance_scheduler_workers"} <= _tables(
            engine
        )
        with engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT version_num FROM alembic_version"))
                == HEAD
            )

        # Resuming deliberately lets the same downgrade proceed.
        with engine.begin() as connection:
            connection.execute(
                text(
                    "UPDATE finance_scheduler_control SET state = 'running' "
                    "WHERE key = 'reconciliation_scheduler'"
                )
            )
        _migrate(config, engine, "downgrade", PARENT)

        tables = _tables(engine)
        assert "finance_scheduler_control" not in tables
        assert "finance_scheduler_workers" not in tables
        with engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT version_num FROM alembic_version"))
                == PARENT
            )

        _migrate(config, engine, "upgrade", "head")
        tables = _tables(engine)
        assert {"finance_scheduler_control", "finance_scheduler_workers"} <= tables
        with engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT version_num FROM alembic_version"))
                == HEAD
            )
        # A fresh table set means no pause was carried across the round trip.
        with engine.connect() as connection:
            assert (
                connection.scalar(
                    text("SELECT count(*) FROM finance_scheduler_control")
                )
                == 0
            )
    finally:
        engine.dispose()
