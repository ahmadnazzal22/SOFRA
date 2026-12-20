import os
import re
from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.core.config import get_database_url, get_test_database_url


_SCHEMA_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")


def _validate_schema_name(schema: str) -> str:
    """Validate and return a safe schema name.

    Allows only ASCII letters, digits, and underscore. Rejects empty
    strings and any other characters to prevent SQL injection via
    SET search_path.
    """
    if not schema:
        raise RuntimeError("SOFRA_DB_SCHEMA must not be empty.")
    if not _SCHEMA_PATTERN.fullmatch(schema):
        raise RuntimeError(
            "SOFRA_DB_SCHEMA contains invalid characters. "
            "Only ASCII letters, digits, and underscore are allowed."
        )
    return schema


def _get_search_path() -> str:
    raw = os.getenv("SOFRA_DB_SCHEMA")
    if raw is None:
        raw = "sofra_core"
    raw = raw.strip()
    schema = _validate_schema_name(raw)
    return f'"{schema}", public'


def _set_search_path(dbapi_connection, connection_record):
    search_path = _get_search_path()
    cursor = dbapi_connection.cursor()
    cursor.execute(f"SET search_path TO {search_path}")
    cursor.close()


def _ensure_not_testing() -> None:
    if os.getenv("SOFRA_TESTING") == "1":
        raise RuntimeError(
            "The application database is disabled during tests; use TEST_DATABASE_URL."
        )


def create_database_engine() -> Engine:
    _ensure_not_testing()
    engine = create_engine(
        get_database_url(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    event.listen(engine, "connect", _set_search_path)
    return engine


def create_test_database_engine(poolclass=NullPool) -> Engine:
    # Tests use a disposable cluster with a low default max_connections (100).
    # NullPool creates/closes a connection per checkout, preventing accumulation.
    # Application code (direct engine creation) is unchanged; only the test harness
    # engine factory uses NullPool to avoid pool proliferation.
    engine = create_engine(
        get_test_database_url(),
        pool_pre_ping=True,
        poolclass=poolclass,
        connect_args={"connect_timeout": 5},
    )
    event.listen(engine, "connect", _set_search_path)
    return engine


_engine: Engine | None = None
_test_factories: dict[str, sessionmaker] = {}


def get_engine() -> Engine:
    global _engine
    _ensure_not_testing()
    if _engine is None:
        _engine = create_database_engine()
    return _engine


def get_session_factory() -> sessionmaker:
    """Production factory bound to the application ``DATABASE_URL``."""
    _ensure_not_testing()
    return sessionmaker(
        bind=get_engine(),
        autoflush=False,
        expire_on_commit=False,
    )


def get_test_session_factory() -> sessionmaker:
    """Factory bound to ``TEST_DATABASE_URL`` for the isolated test cluster.

    Keyed by URL: tests may swap ``TEST_DATABASE_URL`` to a second disposable
    cluster, and a factory cached for a torn-down cluster would point at a
    closed database. ``NullPool`` means an unused engine holds no connection.
    """
    url = str(get_test_database_url())
    factory = _test_factories.get(url)
    if factory is None:
        factory = sessionmaker(
            bind=create_test_database_engine(),
            autoflush=False,
            expire_on_commit=False,
        )
        _test_factories[url] = factory
    return factory


def get_db() -> Generator[Session, None, None]:
    if os.getenv("SOFRA_ENVIRONMENT") == "test":
        session_factory = get_test_session_factory()
    else:
        session_factory = get_session_factory()
    with session_factory() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
