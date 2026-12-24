"""Phase D completion migration: graph position, safety and real roundtrip."""

from __future__ import annotations

import os
import runpy
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from tests.ephemeral_postgres import BACKEND_ROOT, ephemeral_test_database

MIGRATION = (
    Path(__file__).parents[1]
    / "migrations"
    / "versions"
    / "g20261124_brand_scope_and_hours.py"
)


def test_migration_extends_the_single_head_without_rewriting_history() -> None:
    migration = runpy.run_path(str(MIGRATION))
    assert migration["revision"] == "g20261124scope"
    assert migration["down_revision"] == "f20261123cour"

    source = MIGRATION.read_text(encoding="utf-8")
    upgrade_source = source.split("def upgrade() -> None:", 1)[1].split(
        "def downgrade() -> None:", 1
    )[0]
    downgrade_source = source.split("def downgrade() -> None:", 1)[1]

    # Additive and non-destructive: no seeded rows, no extension or data drops.
    assert "INSERT INTO" not in upgrade_source.upper()
    assert "DELETE FROM" not in upgrade_source.upper()
    assert "CREATE EXTENSION" not in source.upper()
    assert "DROP EXTENSION" not in downgrade_source.upper()
    assert "Refusing to drop non-empty" in downgrade_source
    assert "brand_memberships" in upgrade_source
    assert "brand_membership_branches" in upgrade_source
    assert "branch_opening_hour_exceptions" in upgrade_source


def test_phase_d_upgrade_and_downgrade_roundtrip_on_isolated_cluster() -> None:
    with ephemeral_test_database() as database:
        engine = create_engine(
            database.test_url,
            connect_args={
                "connect_timeout": 5,
                "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
            },
        )
        try:
            with engine.begin() as connection:
                config = Config(str(BACKEND_ROOT / "alembic.ini"))
                config.attributes["connection"] = connection
                script = ScriptDirectory.from_config(config)
                heads = script.get_heads()
                assert len(heads) == 1, f"migration graph branched: {heads}"
                head_revision = heads[0]
                known = {rev.revision for rev in script.walk_revisions()}
                # The brand migration must be part of the chain, whatever the
                # current head is: later migrations legitimately extend it.
                assert "g20261124scope" in known
                database_revision = connection.scalar(
                    text("SELECT version_num FROM alembic_version")
                )
                assert database_revision == head_revision, (
                    "cluster is not at the script head: "
                    f"database={database_revision!r} script_head={head_revision!r} "
                    f"revisions={sorted(known)}"
                )
                tables = set(inspect(connection).get_table_names())
                assert {
                    "brand_memberships",
                    "brand_membership_branches",
                    "branch_opening_hour_exceptions",
                } <= tables

                # A failed row upgraded from h has no retry columns yet. The
                # additive revision must give it attempts=1 and NULL next time,
                # which the due-retry selector treats as immediately due.
                command.downgrade(config, "h20261125int")
                assert (
                    connection.scalar(text("SELECT version_num FROM alembic_version"))
                    == "h20261125int"
                )
                legacy_columns = {
                    column["name"]
                    for column in inspect(connection).get_columns(
                        "finance_webhook_events"
                    )
                }
                assert "next_attempt_at" not in legacy_columns
                connection.execute(
                    text(
                        "INSERT INTO finance_webhook_events "
                        "(id, provider_code, event_id, payload_hash, "
                        " signature_verified, status) "
                        "VALUES (gen_random_uuid(), 'legacy', "
                        "'legacy-null-next-attempt', 'legacy-hash', TRUE, 'failed')"
                    )
                )
                command.upgrade(config, "head")
                legacy = connection.execute(
                    text(
                        "SELECT attempts, next_attempt_at "
                        "FROM finance_webhook_events "
                        "WHERE event_id = 'legacy-null-next-attempt'"
                    )
                ).one()
                assert legacy.attempts == 1
                assert legacy.next_attempt_at is None

                command.downgrade(config, "f20261123cour")
                assert (
                    connection.scalar(text("SELECT version_num FROM alembic_version"))
                    == "f20261123cour"
                )
                tables = set(inspect(connection).get_table_names())
                assert "brand_memberships" not in tables
                assert "brand_membership_branches" not in tables
                assert "branch_opening_hour_exceptions" not in tables
                branch_columns = {
                    column["name"]
                    for column in inspect(connection).get_columns("branches")
                }
                assert "delivery_enabled" not in branch_columns
                assert "temporarily_closed_until" not in branch_columns
                # Existing Phase D data survives the downgrade untouched.
                assert connection.scalar(text("SELECT count(*) FROM brands")) > 0

                command.upgrade(config, "head")
                assert (
                    connection.scalar(text("SELECT version_num FROM alembic_version"))
                    == head_revision
                )
                assert connection.scalar(text("SELECT count(*) FROM brands")) > 0
        finally:
            engine.dispose()
