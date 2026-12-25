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

    if url.drivername in {"postgresql", "postgresql+psycopg"}:
        return url.set(drivername="postgresql+psycopg")
    if url.drivername == "postgresql+pg8000":
        return url
    raise RuntimeError(
        f"{variable_name} must use PostgreSQL with Psycopg 3 or pg8000."
    )


def get_database_url() -> URL:
    return _database_url_from_environment("DATABASE_URL")


def get_test_database_url() -> URL:
    url = _database_url_from_environment("TEST_DATABASE_URL")
    # ``sofra_test`` is the main lineage's test database. A ``sofra_test*``
    # suffix is accepted so a worktree or verification run can use its own
    # isolated database (``sofra_test_data``, ``sofra_test_unified``, ...)
    # instead of sharing one schema with another worktree. Development and
    # production names are still refused outright.
    if not url.database or not url.database.startswith("sofra_test"):
        raise RuntimeError(
            "TEST_DATABASE_URL must target a 'sofra_test*' database; "
            "refusing to run tests."
        )
    return url


# The partner dashboard is a client-rendered SPA served from a different origin
# than the API, so CORS is required. Defaults cover local development only;
# production must set CORS_ALLOWED_ORIGINS explicitly (comma-separated, no
# wildcard).
_DEFAULT_CORS_ORIGINS = (
    "http://localhost:3000",
    "http://127.0.0.1:3000",
)


def get_cors_allowed_origins() -> list[str]:
    value = os.getenv("CORS_ALLOWED_ORIGINS")
    if not value:
        return list(_DEFAULT_CORS_ORIGINS)
    origins = [origin.strip() for origin in value.split(",") if origin.strip()]
    return origins or list(_DEFAULT_CORS_ORIGINS)
