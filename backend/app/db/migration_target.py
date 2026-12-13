"""Decide which database Alembic is allowed to migrate.

Historically ``migrations/env.py`` hard-coded ``sofra_test`` as the only
migratable database. That protected the development data, but it also made it
impossible to provision an empty ``sofra_dev`` (which left the running backend
without application tables).

This module keeps the restriction explicit while allowing a *deliberate*
one-off upgrade of the development database:

* ``SOFRA_MIGRATION_DATABASE`` selects the target. It defaults to
  ``sofra_test`` and is limited to an allowlist (``sofra_test``, ``sofra_dev``).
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

ALLOWED_MIGRATION_DATABASES: frozenset[str] = frozenset({"sofra_test", "sofra_dev"})
DEFAULT_MIGRATION_DATABASE = "sofra_test"
TARGET_ENVIRONMENT_VARIABLE = "SOFRA_MIGRATION_DATABASE"
CONFIRM_ENVIRONMENT_VARIABLE = "SOFRA_MIGRATION_CONFIRM"


class MigrationTargetError(RuntimeError):
    """Raised when the requested migration target is not permitted."""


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
    if requested not in ALLOWED_MIGRATION_DATABASES:
        allowed = ", ".join(sorted(ALLOWED_MIGRATION_DATABASES))
        raise MigrationTargetError(
            f"{TARGET_ENVIRONMENT_VARIABLE} must be one of: {allowed}."
        )

    url = get_database_url()
    if url.database != requested:
        raise MigrationTargetError(
            f"{TARGET_ENVIRONMENT_VARIABLE}={requested!r} does not match the "
            f"database in DATABASE_URL ({url.database!r}); refusing to migrate."
        )

    requires_confirmation = requested != DEFAULT_MIGRATION_DATABASE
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
