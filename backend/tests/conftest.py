import os
import uuid
from collections.abc import Callable, Generator

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.db.session import create_test_database_engine
from tests.ephemeral_postgres import EphemeralDatabase, ephemeral_test_database

# ``tests.test_http_auth`` defines the shared ASGI fixtures (``http_env`` and the
# ``auth_settings`` it depends on). Importing them here registers them for every
# test module, so a suite other than ``test_http_auth`` can request ``http_env``
# without importing the fixture into its own namespace (where the name would be
# shadowed by the test parameter and flagged as a redefinition). If ``httpx`` is
# absent, ``test_http_auth`` skips itself at import time; the HTTP suites are
# expected to skip in that case too, so the import failure is swallowed.
try:  # pragma: no cover - httpx is an approved dev dependency
    from tests.test_http_auth import auth_settings, http_env  # noqa: F401
except ImportError:  # pragma: no cover
    pass


def pytest_configure() -> None:
    os.environ["SOFRA_TESTING"] = "1"
    os.environ.setdefault("GOOGLE_CLIENT_ID", "sofra-test-client.apps.googleusercontent.com")
    os.environ.setdefault("SOFRA_GOOGLE_DEV_PROVIDER", "1")


@pytest.fixture(scope="session", autouse=True)
def isolated_test_database() -> Generator[EphemeralDatabase, None, None]:
    """Rewrite DB environment variables to a disposable migrated cluster."""
    with ephemeral_test_database() as database:
        yield database


@pytest.fixture(scope="session")
def test_engine(
    isolated_test_database: EphemeralDatabase,
) -> Generator[Engine, None, None]:
    assert isolated_test_database.test_url.startswith("postgresql+psycopg://")
    engine = create_test_database_engine()
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def purge_audit_rows(test_engine: Engine) -> Callable[[list[uuid.UUID]], int]:
    """Delete exactly the audit rows a test created, through the privileged path.

    ``auth_audit_logs`` is append-only (migration ``c20261112audit``): tests may
    not issue a plain DELETE. The maintenance function is the supported route,
    and it only accepts an explicit id list, so no other test's rows can be hit.
    """

    def _purge(ids: list[uuid.UUID]) -> int:
        payload = [uuid.UUID(str(item)) for item in ids]
        if not payload:
            return 0
        with test_engine.begin() as connection:
            deleted = connection.execute(
                text("SELECT auth_audit_log_purge_ids(:ids)"), {"ids": payload}
            ).scalar_one()
        return int(deleted or 0)

    return _purge
