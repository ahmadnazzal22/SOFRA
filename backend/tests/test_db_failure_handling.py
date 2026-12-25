"""Behaviour of the public API when the database cannot be reached.

Nothing here changes product behaviour: it locks in the property that a
database outage produces a generic failure response and never echoes the
connection string, host, port or credentials back to the client.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.db.session import get_db
from app.main import app

_FAILURE_DETAIL = (
    'connection to server at "127.0.0.1", port 55432 failed: '
    'password authentication failed for user "sofra"'
)


def _unreachable_database() -> Iterator[None]:
    raise OperationalError("SELECT 1", {}, Exception(_FAILURE_DETAIL))


@pytest.fixture
def offline_db_client() -> Iterator[TestClient]:
    app.dependency_overrides[get_db] = _unreachable_database
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.clear()


def test_catalog_request_fails_generically_when_the_database_is_down(
    offline_db_client: TestClient,
) -> None:
    response = offline_db_client.get("/branches")

    assert response.status_code == 500
    body = response.text
    assert _FAILURE_DETAIL not in body
    for fragment in ("55432", "password", "sofra", "Traceback", "OperationalError"):
        assert fragment not in body


# NOTE: a framework-level 500 is produced by Starlette's ServerErrorMiddleware,
# which runs outside the app's own middleware, so that response does not carry
# the hardening headers added for normal responses. This is a documented
# limitation in SOFRA_ANDROID_READINESS_REPORT.md, not an assertion here.


def test_liveness_probe_does_not_depend_on_the_database(
    offline_db_client: TestClient,
) -> None:
    response = offline_db_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
