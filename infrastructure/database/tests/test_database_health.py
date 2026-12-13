"""Automated database-health checks for the SOFRA infrastructure.

Run with the backend virtualenv after setting DATABASE_URL / TEST_DATABASE_URL
through scripts/Run-DatabaseTests.ps1. No secret values are logged.
"""

from __future__ import annotations

import os

import pytest
import psycopg

MANDATORY = {
    "postgis": "3.7",
    "vector": "0.8.7",
    "pg_stat_statements": None,
    "pg_trgm": None,
    "unaccent": None,
    "btree_gin": None,
    "btree_gist": None,
}


def _dsn(variable: str) -> str:
    value = os.environ[variable]
    return value.replace("postgresql+psycopg://", "postgresql://", 1)


def _connect(variable: str):
    return psycopg.connect(_dsn(variable), connect_timeout=5)


@pytest.mark.parametrize("variable", ["DATABASE_URL", "TEST_DATABASE_URL"])
def test_mandatory_extensions(variable: str) -> None:
    with _connect(variable) as connection:
        versions = dict(
            connection.execute(
                "SELECT extname, extversion FROM pg_extension"
            ).fetchall()
        )
    for name, prefix in MANDATORY.items():
        assert name in versions, f"{name} missing from {variable}"
        if prefix:
            assert versions[name].startswith(prefix), (name, versions[name])


@pytest.mark.parametrize(
    ("variable", "database"),
    [("DATABASE_URL", "sofra_dev"), ("TEST_DATABASE_URL", "sofra_test")],
)
def test_database_identity(variable: str, database: str) -> None:
    with _connect(variable) as connection:
        assert connection.execute("SELECT current_database()").fetchone()[0] == database
        version = connection.execute("SHOW server_version").fetchone()[0]
        assert version.startswith("18."), version


def test_application_roles_are_not_superusers() -> None:
    with _connect("DATABASE_URL") as connection:
        rows = connection.execute(
            """
            SELECT rolname, rolsuper, rolcanlogin
            FROM pg_roles
            WHERE rolname IN
              ('sofra_app_dev', 'sofra_app_test', 'sofra_migrations', 'sofra_monitor')
            """
        ).fetchall()
    assert len(rows) == 4
    for name, is_superuser, can_login in rows:
        assert is_superuser is False, name
        assert can_login is True, name


def test_development_database_has_no_business_seed_data() -> None:
    with _connect("DATABASE_URL") as connection:
        for table in ("stores", "branches", "users", "orders"):
            exists = connection.execute(
                "SELECT to_regclass(%s)", (f"public.{table}",)
            ).fetchone()[0]
            if exists is None:
                continue
            count = connection.execute(f"SELECT count(*) FROM public.{table}").fetchone()[0]
            assert count == 0, f"unexpected rows in sofra_dev.{table}"
