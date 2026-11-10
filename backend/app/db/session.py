import os
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_database_url, get_test_database_url


def _ensure_not_testing() -> None:
    if os.getenv("SOFRA_TESTING") == "1":
        raise RuntimeError(
            "The application database is disabled during tests; use TEST_DATABASE_URL."
        )


def create_database_engine() -> Engine:
    _ensure_not_testing()
    return create_engine(
        get_database_url(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )


def create_test_database_engine() -> Engine:
    return create_engine(
        get_test_database_url(),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )


_engine: Engine | None = None


def get_engine() -> Engine:
    global _engine
    _ensure_not_testing()
    if _engine is None:
        _engine = create_database_engine()
    return _engine


def get_db() -> Generator[Session, None, None]:
    session_factory = sessionmaker(
        bind=get_engine(),
        autoflush=False,
        expire_on_commit=False,
    )
    with session_factory() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
