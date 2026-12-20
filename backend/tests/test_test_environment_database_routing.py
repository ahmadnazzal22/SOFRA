from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace

from app.db import session as database_session


def test_test_environment_routes_api_sessions_to_test_database_factory(
    monkeypatch,
) -> None:
    observed = SimpleNamespace(committed=False)

    @contextmanager
    def fake_session():
        yield observed

    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setattr(
        database_session,
        "get_test_session_factory",
        lambda: lambda: fake_session(),
    )
    monkeypatch.setattr(
        database_session,
        "get_session_factory",
        lambda: (_ for _ in ()).throw(
            AssertionError("The test environment must not use DATABASE_URL.")
        ),
    )
    monkeypatch.setattr(
        observed,
        "commit",
        lambda: setattr(observed, "committed", True),
        raising=False,
    )

    generator = database_session.get_db()
    assert next(generator) is observed
    try:
        next(generator)
    except StopIteration:
        pass

    assert observed.committed
