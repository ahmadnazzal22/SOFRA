"""Guard rails for the Alembic migration target.

``migrations/env.py`` used to accept ``sofra_test`` only. The development
database now also has to be provisionable, so the target is resolved by
:mod:`app.db.migration_target`. These tests pin the safety rules: an allowlist,
a ``DATABASE_URL``/target match, an explicit confirmation for ``sofra_dev``,
and a hard refusal while ``SOFRA_TESTING=1``.
"""

from __future__ import annotations

import pytest

from app.db.migration_target import (
    ALLOWED_MIGRATION_DATABASES,
    CONFIRM_ENVIRONMENT_VARIABLE,
    DEFAULT_MIGRATION_DATABASE,
    TARGET_ENVIRONMENT_VARIABLE,
    MigrationTargetError,
    resolve_migration_target,
)

DEV_URL = "postgresql+psycopg://sofra:test-password@127.0.0.1:55432/sofra_dev"
TEST_URL = "postgresql+psycopg://sofra:test-password@127.0.0.1:55432/sofra_test"


@pytest.fixture(autouse=True)
def _clear_guard_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # ``tests/conftest.py`` sets SOFRA_TESTING=1 for the suite; migrations are
    # disabled in that mode, so every test opts back in explicitly.
    monkeypatch.delenv("SOFRA_TESTING", raising=False)
    monkeypatch.delenv(TARGET_ENVIRONMENT_VARIABLE, raising=False)
    monkeypatch.delenv(CONFIRM_ENVIRONMENT_VARIABLE, raising=False)


def _set_database_url(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("DATABASE_URL", value)


def test_allowlist_is_exactly_the_two_workspace_databases() -> None:
    assert ALLOWED_MIGRATION_DATABASES == frozenset({"sofra_test", "sofra_dev"})
    assert DEFAULT_MIGRATION_DATABASE == "sofra_test"


def test_default_target_is_sofra_test(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_database_url(monkeypatch, TEST_URL)

    target = resolve_migration_target()

    assert target.database == "sofra_test"
    assert target.requires_confirmation is False


def test_dev_target_requires_explicit_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_database_url(monkeypatch, DEV_URL)
    monkeypatch.setenv(TARGET_ENVIRONMENT_VARIABLE, "sofra_dev")

    with pytest.raises(MigrationTargetError, match="SOFRA_MIGRATION_CONFIRM"):
        resolve_migration_target()


def test_dev_target_rejects_mismatched_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_database_url(monkeypatch, DEV_URL)
    monkeypatch.setenv(TARGET_ENVIRONMENT_VARIABLE, "sofra_dev")
    monkeypatch.setenv(CONFIRM_ENVIRONMENT_VARIABLE, "sofra_test")

    with pytest.raises(MigrationTargetError):
        resolve_migration_target()


def test_dev_target_is_allowed_with_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_database_url(monkeypatch, DEV_URL)
    monkeypatch.setenv(TARGET_ENVIRONMENT_VARIABLE, "sofra_dev")
    monkeypatch.setenv(CONFIRM_ENVIRONMENT_VARIABLE, "sofra_dev")

    target = resolve_migration_target()

    assert target.database == "sofra_dev"
    assert target.requires_confirmation is True
    assert target.url.database == "sofra_dev"


@pytest.mark.parametrize(
    "requested",
    ["postgres", "sofra_prod", "sofra_dev ", "", "SOFRA_DEV"],
)
def test_targets_outside_the_allowlist_are_refused(
    monkeypatch: pytest.MonkeyPatch, requested: str
) -> None:
    _set_database_url(monkeypatch, DEV_URL)
    monkeypatch.setenv(TARGET_ENVIRONMENT_VARIABLE, requested)
    monkeypatch.setenv(CONFIRM_ENVIRONMENT_VARIABLE, requested)

    if requested.strip() == "":
        # An empty value falls back to the default target, which does not match
        # the URL's database, so the mismatch rule refuses it.
        with pytest.raises(MigrationTargetError):
            resolve_migration_target()
        return

    with pytest.raises(MigrationTargetError):
        resolve_migration_target()


def test_target_must_match_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_database_url(monkeypatch, TEST_URL)
    monkeypatch.setenv(TARGET_ENVIRONMENT_VARIABLE, "sofra_dev")
    monkeypatch.setenv(CONFIRM_ENVIRONMENT_VARIABLE, "sofra_dev")

    with pytest.raises(MigrationTargetError, match="does not match"):
        resolve_migration_target()


def test_migrations_are_disabled_while_testing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _set_database_url(monkeypatch, DEV_URL)
    monkeypatch.setenv(TARGET_ENVIRONMENT_VARIABLE, "sofra_dev")
    monkeypatch.setenv(CONFIRM_ENVIRONMENT_VARIABLE, "sofra_dev")
    monkeypatch.setenv("SOFRA_TESTING", "1")

    with pytest.raises(MigrationTargetError, match="SOFRA_TESTING"):
        resolve_migration_target()


def test_non_postgresql_urls_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    _set_database_url(monkeypatch, "mysql+pymysql://sofra:test@127.0.0.1/sofra_dev")
    monkeypatch.setenv(TARGET_ENVIRONMENT_VARIABLE, "sofra_dev")
    monkeypatch.setenv(CONFIRM_ENVIRONMENT_VARIABLE, "sofra_dev")

    with pytest.raises(RuntimeError, match="PostgreSQL"):
        resolve_migration_target()


def test_missing_database_url_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        resolve_migration_target()
