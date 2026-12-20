"""Database bootstrap entry point for Render deployments.

Runs Alembic migrations against the approved Neon test database only
(``sofra-test-render`` / branch ``test`` / database ``sofra_test``) using a
PostgreSQL advisory lock so two instances never migrate concurrently.
Exits non-zero on any failed check; never starts Uvicorn unless migrations
succeed. Reads secrets exclusively from environment variables — none are
hard-coded here.
"""

from __future__ import annotations

import os
import sys
from typing import NoReturn

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, text

from app.core.config import get_database_url
from app.db.migration_target import resolve_migration_target
from app.db.session import _get_search_path


def _set_search_path(dbapi_connection, connection_record):
    search_path = _get_search_path()
    cursor = dbapi_connection.cursor()
    cursor.execute(f"SET search_path TO {search_path}")
    cursor.close()


def _fail(message: str) -> NoReturn:
    print(f"FATAL: {message}", file=sys.stderr)
    sys.exit(1)


def _require_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        _fail(f"{name} must be set.")
    return value


def _verify_database_name(url) -> None:
    expected = "sofra_test"
    if url.database != expected:
        _fail(
            f"DATABASE_URL targets '{url.database}', expected '{expected}'. "
            f"Aborting migration to protect other databases."
        )


def _verify_user(conn) -> None:
    row = conn.execute(text("SELECT current_user")).scalar()
    if row != "sofra_test_owner":
        _fail(f"Connected as '{row}', expected 'sofra_test_owner'.")


def _verify_schema(conn) -> None:
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core")
    if schema != "sofra_core":
        _fail(f"SOFRA_DB_SCHEMA is '{schema}', expected 'sofra_core'.")
    exists = conn.execute(
        text("SELECT EXISTS (SELECT 1 FROM information_schema.schemata WHERE schema_name = :s)"),
        {"s": schema},
    ).scalar()
    if not exists:
        _fail(f"Schema '{schema}' does not exist in the database.")


def _acquire_migration_lock(conn) -> None:
    """PostgreSQL advisory lock: only one instance migrates at a time."""
    lock_id = 0x534F465241  # "SOFRA" as an int32-friendly value
    acquired = conn.execute(
        text("SELECT pg_try_advisory_xact_lock(:lock_id)"),
        {"lock_id": lock_id},
    ).scalar()
    if not acquired:
        _fail("Another instance is already running migrations. Aborting.")


def _verify_app_tables(conn) -> None:
    schema = os.getenv("SOFRA_DB_SCHEMA", "sofra_core")
    tables = conn.execute(
        text(
            "SELECT tablename FROM pg_tables WHERE schemaname = :s ORDER BY tablename"
        ),
        {"s": schema},
    ).scalars().all()
    if not tables:
        _fail(f"No tables found in schema '{schema}' after migration.")


def main() -> None:
    # 1. Validate migration target and database URL.
    target = resolve_migration_target()
    if target.database != "sofra_test":
        _fail(f"Migration target is '{target.database}', expected 'sofra_test'.")

    _verify_database_name(target.url)

    # 2. Validate Neon project/branch pinning (identifiers, not secrets).
    project_id = _require_env("SOFRA_TEST_NEON_PROJECT_ID")
    branch_id = _require_env("SOFRA_TEST_NEON_BRANCH_ID")
    if project_id != "shiny-haze-64305107":
        _fail(f"SOFRA_TEST_NEON_PROJECT_ID mismatch: {project_id}")
    if branch_id != "br-dark-cloud-belnx5ue":
        _fail(f"SOFRA_TEST_NEON_BRANCH_ID mismatch: {branch_id}")

    # 3. Connect and enforce safety checks inside one transaction.
    engine = create_engine(
        target.url,
        pool_pre_ping=True,
        connect_args={"connect_timeout": 10},
    )
    event.listen(engine, "connect", _set_search_path)
    with engine.begin() as connection:
        _verify_user(connection)
        _verify_schema(connection)
        _acquire_migration_lock(connection)

        # 4. Run Alembic migrations within the same locked transaction.
        alembic_cfg = Config("alembic.ini")
        alembic_cfg.attributes["connection"] = connection
        command.upgrade(alembic_cfg, "head")

        # 5. Verify migration state and application tables.
        command.current(alembic_cfg)
        _verify_app_tables(connection)

    engine.dispose()
    print("Bootstrap complete: migrations applied to sofra_test / sofra_core.")


if __name__ == "__main__":
    main()
