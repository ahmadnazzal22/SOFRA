import os

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError


def _database_url_from_environment(variable_name: str) -> URL:
    value = os.getenv(variable_name)
    if not value:
        raise RuntimeError(f"{variable_name} must be set.")

    try:
        url = make_url(value)
    except ArgumentError:
        raise RuntimeError(f"{variable_name} is not a valid database URL.") from None

    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise RuntimeError(f"{variable_name} must use PostgreSQL with Psycopg 3.")

    return url.set(drivername="postgresql+psycopg")


def get_database_url() -> URL:
    return _database_url_from_environment("DATABASE_URL")


def get_test_database_url() -> URL:
    url = _database_url_from_environment("TEST_DATABASE_URL")
    if url.database != "sofra_test":
        raise RuntimeError(
            "TEST_DATABASE_URL must target 'sofra_test'; refusing to run tests."
        )
    return url
