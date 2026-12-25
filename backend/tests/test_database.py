import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

from app.core.config import get_test_database_url
from app.db.session import create_database_engine, get_engine


def test_test_url_rejects_development_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://sofra:placeholder@127.0.0.1:55432/sofra_dev",
    )
    with pytest.raises(RuntimeError, match=r"must target a 'sofra_test\*' database"):
        get_test_database_url()


def test_test_url_accepts_an_isolated_test_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(
        "TEST_DATABASE_URL",
        "postgresql+psycopg://sofra:placeholder@127.0.0.1:55432/sofra_test_unified",
    )
    assert get_test_database_url().database == "sofra_test_unified"


def test_application_database_engine_is_disabled_during_tests() -> None:
    with pytest.raises(RuntimeError, match="disabled during tests"):
        get_engine()
    with pytest.raises(RuntimeError, match="disabled during tests"):
        create_database_engine()


def test_database_connection_targets_test_database(test_engine: Engine) -> None:
    with test_engine.connect() as connection:
        database_name = connection.scalar(text("SELECT current_database()"))
    assert database_name == get_test_database_url().database
    assert database_name.startswith("sofra_test")


def test_simple_sql_query(test_engine: Engine) -> None:
    with test_engine.connect() as connection:
        assert connection.scalar(text("SELECT 1")) == 1


def test_postgis_extension_is_enabled(test_engine: Engine) -> None:
    with test_engine.connect() as connection:
        enabled = connection.scalar(
            text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'postgis')")
        )
    assert enabled is True


def test_sqlalchemy_session(test_engine: Engine) -> None:
    with Session(test_engine) as session:
        assert (
            session.scalar(text("SELECT current_database()"))
            == get_test_database_url().database
        )


def test_test_url_uses_supported_driver() -> None:
    # The test database may be reached through either supported driver: Psycopg 3
    # in container/CI environments and pg8000 where the Psycopg binary is blocked.
    assert make_url(get_test_database_url()).drivername in {
        "postgresql+psycopg",
        "postgresql+pg8000",
    }
