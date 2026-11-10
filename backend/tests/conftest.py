import os
from collections.abc import Generator

import pytest
from sqlalchemy.engine import Engine

from app.db.session import create_test_database_engine


def pytest_configure() -> None:
    os.environ["SOFRA_TESTING"] = "1"


@pytest.fixture(scope="session")
def test_engine() -> Generator[Engine, None, None]:
    engine = create_test_database_engine()
    yield engine
    engine.dispose()
