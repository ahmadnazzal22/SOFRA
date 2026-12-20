"""Provision the three global roles authentication depends on.

The migrations create the ``roles`` table but deliberately do not seed it, so a
freshly migrated database cannot register or log in users until the global role
rows exist (``register_customer`` looks up ``Role.key == "customer"``).

This command only *inserts missing* rows from the approved catalogue. It never
updates, replaces, or deletes anything, and it is safe to run more than once.

Usage (inside the backend container, so ``DATABASE_URL`` already points at the
development database)::

    SOFRA_SEED_CONFIRM_DATABASE=sofra_dev python -m app.scripts.seed_global_roles

Guards:

* ``SOFRA_SEED_CONFIRM_DATABASE`` must repeat the target database name;
* ``sofra_test`` is refused outright;
* ``SOFRA_TESTING=1`` disables the command;
* the live connection's ``current_database()`` must match the confirmation.
"""

from __future__ import annotations

import os

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.session import create_database_engine
from app.models.identity import Role

CONFIRM_ENVIRONMENT_VARIABLE = "SOFRA_SEED_CONFIRM_DATABASE"

# The approved global role catalogue, in the order the application expects.
GLOBAL_ROLES: tuple[tuple[str, str], ...] = (
    ("customer", "Customer"),
    ("courier", "Courier"),
    ("admin", "Admin"),
)


class SeedTargetError(RuntimeError):
    """Raised when the requested seed target is not permitted."""


def validate_seed_target(database_name: str, confirmation: str | None) -> None:
    """Refuse anything but an explicitly confirmed, non-test database."""

    if database_name == "sofra_test":
        raise SeedTargetError(
            "Global role seeding is not allowed on 'sofra_test'; "
            "the test fixtures provision their own roles."
        )
    if not confirmation:
        raise SeedTargetError(
            f"{CONFIRM_ENVIRONMENT_VARIABLE} must be set to the target database name."
        )
    if confirmation != database_name:
        raise SeedTargetError(
            f"{CONFIRM_ENVIRONMENT_VARIABLE}={confirmation!r} does not match the "
            f"connected database {database_name!r}."
        )


def seed_global_roles(session: Session) -> list[str]:
    """Insert the missing global roles; return the keys that were added."""

    added: list[str] = []
    for key, name in GLOBAL_ROLES:
        exists = session.scalar(select(Role.id).where(Role.key == key))
        if exists is None:
            session.add(Role(key=key, name=name))
            added.append(key)
    session.flush()
    return added


def main() -> None:
    if os.getenv("SOFRA_TESTING") == "1":
        raise SystemExit("Global role seeding is disabled while SOFRA_TESTING=1.")

    engine = create_database_engine()
    try:
        with engine.connect() as connection:
            database_name = connection.scalar(text("SELECT current_database()"))
        validate_seed_target(database_name, os.getenv(CONFIRM_ENVIRONMENT_VARIABLE))

        with Session(engine) as session, session.begin():
            added = seed_global_roles(session)

        with engine.connect() as connection:
            present = list(
                connection.scalars(select(Role.key).order_by(Role.key))
            )
    finally:
        engine.dispose()

    print(f"Database: {database_name}")
    print(f"Roles added: {', '.join(added) if added else 'none'}")
    print(f"Roles now present: {', '.join(present)}")


if __name__ == "__main__":
    main()
