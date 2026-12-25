"""Decide which database Alembic is allowed to migrate.

Historically ``migrations/env.py`` hard-coded ``sofra_test`` as the only
migratable database. That protected the development data, but it also made it
impossible to provision an empty ``sofra_dev`` (which left the running backend
without application tables).

This module keeps the restriction explicit while allowing a *deliberate*
one-off upgrade of the development database:

* ``SOFRA_MIGRATION_DATABASE`` selects the target. It defaults to
  ``sofra_test`` and is limited to the workspace databases: ``sofra_dev``,
  ``sofra_test`` and any isolated ``sofra_test*`` database (for example
  ``sofra_test_unified``). The ``sofra_test*`` family is shared by every
  worktree as *isolated, disposable* database names, so a verification run
  never migrates the database another worktree's tests use.
* ``DATABASE_URL`` must point at the very same database; a mismatch aborts.
* ``sofra_dev`` additionally requires ``SOFRA_MIGRATION_CONFIRM=sofra_dev`` so
  a stray command can never touch the development data by accident.
* Migrations refuse to run while ``SOFRA_TESTING=1``.
* The caller must still verify ``SELECT current_database()`` on the live
  connection; :func:`resolve_migration_target` only inspects configuration.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from sqlalchemy.engine import URL

from app.core.config import get_database_url

ALLOWED_MIGRATION_DATABASES: frozenset[str] = frozenset(
    {"sofra_test", "sofra_dev", "sofra_e2e", "sofra_catalog_dev"}
)
ISOLATED_TEST_DATABASE_PREFIX = "sofra_test"
# The persistent catalog-development database. Unlike ``sofra_e2e`` it is *not*
# disposable and unlike ``sofra_dev`` it holds only imported catalog data, so an
# E2E reseed or a test cleanup cannot delete a reviewed demo catalog. It carries
# real data, so it needs the same explicit confirmation as ``sofra_dev``.
CATALOG_DEV_DATABASE_NAME = "sofra_catalog_dev"
CONFIRMATION_REQUIRED_DATABASES: frozenset[str] = frozenset(
    {"sofra_dev", CATALOG_DEV_DATABASE_NAME}
)
# The Playwright browser suite uses its own disposable database, named
# ``sofra_e2e``. It is isolated and disposable by design, like ``sofra_test*``.
ISOLATED_E2E_DATABASE_NAME = "sofra_e2e"
DEFAULT_MIGRATION_DATABASE = "sofra_test"
TARGET_ENVIRONMENT_VARIABLE = "SOFRA_MIGRATION_DATABASE"
CONFIRM_ENVIRONMENT_VARIABLE = "SOFRA_MIGRATION_CONFIRM"


class MigrationTargetError(RuntimeError):
    """Raised when the requested migration target is not permitted."""


def is_allowed_migration_database(name: str) -> bool:
    """Return whether ``name`` is a workspace database Alembic may target.

    ``sofra_dev`` and the bare ``sofra_test`` keep their exact-match rule. Every
    ``sofra_test*`` name is also accepted: those are isolated, disposable test
    databases (one per worktree or verification run), never shared data.
    """

    return (
        name in ALLOWED_MIGRATION_DATABASES
        or (
            name.startswith(ISOLATED_TEST_DATABASE_PREFIX)
            and name != ISOLATED_TEST_DATABASE_PREFIX
        )
        or name == ISOLATED_E2E_DATABASE_NAME
    )


@dataclass(frozen=True)
class MigrationTarget:
    """A validated destination for ``alembic upgrade``."""

    url: URL
    database: str
    requires_confirmation: bool


def resolve_migration_target() -> MigrationTarget:
    """Return the validated migration target from the environment."""

    if os.getenv("SOFRA_TESTING") == "1":
        raise MigrationTargetError(
            "Migrations are disabled while SOFRA_TESTING=1; "
            "tests must create their schema through a supplied connection."
        )

    requested = os.getenv(TARGET_ENVIRONMENT_VARIABLE) or DEFAULT_MIGRATION_DATABASE
    if not is_allowed_migration_database(requested):
        allowed = ", ".join(sorted(ALLOWED_MIGRATION_DATABASES))
        raise MigrationTargetError(
            f"{TARGET_ENVIRONMENT_VARIABLE} must be one of: {allowed}, "
            f"or an isolated '{ISOLATED_TEST_DATABASE_PREFIX}*' database."
        )

    url = get_database_url()
    if url.database != requested:
        raise MigrationTargetError(
            f"{TARGET_ENVIRONMENT_VARIABLE}={requested!r} does not match the "
            f"database in DATABASE_URL ({url.database!r}); refusing to migrate."
        )

    # Only the persistent databases carry data that must never be touched by
    # accident; the isolated ``sofra_test*`` family and ``sofra_e2e`` are
    # disposable by design.
    requires_confirmation = requested in CONFIRMATION_REQUIRED_DATABASES
    if requires_confirmation:
        confirmation = os.getenv(CONFIRM_ENVIRONMENT_VARIABLE) or ""
        if confirmation != requested:
            raise MigrationTargetError(
                f"Migrating {requested!r} requires "
                f"{CONFIRM_ENVIRONMENT_VARIABLE}={requested}."
            )

    return MigrationTarget(
        url=url,
        database=requested,
        requires_confirmation=requires_confirmation,
    )
