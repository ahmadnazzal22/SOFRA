"""Audit-log append-only guarantees (migration ``c20261112audit``).

Proves at the PostgreSQL level that:

* INSERT works;
* UPDATE, DELETE and TRUNCATE are rejected;
* setting a session variable (GUC) from the application connection does not
  bypass the protection;
* a non-privileged application role can neither mutate the table nor execute
  the restricted purge function.

There is no GUC escape hatch by design: retention goes through
``auth_audit_log_purge_ids(uuid[])`` (SECURITY DEFINER, EXECUTE revoked from
PUBLIC) which accepts an explicit id list only.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models.authentication import AuthAuditLog

_AUDIT_SCHEMA = (os.getenv("SOFRA_DB_SCHEMA") or "sofra_core").strip() or "sofra_core"
_AUDIT_TABLE = f"{_AUDIT_SCHEMA}.auth_audit_logs"
_AUDIT_PURGE = f"{_AUDIT_SCHEMA}.auth_audit_log_purge_ids"


def test_purge_function_is_privilege_restricted_and_schema_qualified() -> None:
    migration_path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "c20261112_audit_append_only.py"
    )
    source = migration_path.read_text(encoding="utf-8")

    assert '_PURGE_FUNCTION = f"{_SCHEMA}.auth_audit_log_purge_ids"' in source
    assert "LANGUAGE plpgsql SECURITY DEFINER" in source
    assert "SET search_path = pg_catalog, {_SCHEMA}" in source
    assert "ALTER TABLE {_TABLE} DISABLE TRIGGER {_TRIGGER_ROW}" in source
    assert "DELETE FROM {_TABLE} WHERE id = ANY(p_ids)" in source
    assert "REVOKE ALL ON FUNCTION {_PURGE_FUNCTION}(uuid[]) FROM PUBLIC" in source
    assert "GRANT EXECUTE" not in source.upper()


@pytest.fixture
def db_session(test_engine: Engine) -> Generator[Session, None, None]:
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture
def admin_engine() -> Generator[Engine, None, None]:
    # Only used to construct a short-lived, explicitly privileged role inside a
    # rolled-back transaction. Application and migration roles are unaffected.
    engine = create_engine(
        os.environ["ADMIN_TEST_DATABASE_URL"],
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5},
    )
    try:
        yield engine
    finally:
        engine.dispose()


def _new_row(session: Session) -> AuthAuditLog:
    row = AuthAuditLog(
        event_type="auth.append_only.probe",
        details={"reason": "append-only-test"},
    )
    session.add(row)
    session.flush()
    return row


def test_insert_is_allowed(db_session: Session) -> None:
    row = AuthAuditLog(
        event_type="auth.append_only.insert", details={"reason": "allowed"}
    )
    db_session.add(row)
    db_session.flush()
    assert (
        db_session.scalar(
            text("SELECT count(*) FROM auth_audit_logs WHERE id = :id"),
            {"id": row.id},
        )
        == 1
    )


def test_update_is_rejected(db_session: Session) -> None:
    row = _new_row(db_session)
    with pytest.raises(DBAPIError) as error:
        with db_session.begin_nested():
            db_session.execute(
                text(
                    "UPDATE auth_audit_logs SET event_type = 'tampered' WHERE id = :id"
                ),
                {"id": row.id},
            )
    assert "append-only" in str(error.value)
    assert (
        db_session.scalar(
            text("SELECT event_type FROM auth_audit_logs WHERE id = :id"),
            {"id": row.id},
        )
        == "auth.append_only.probe"
    )


def test_delete_is_rejected(db_session: Session) -> None:
    row = _new_row(db_session)
    with pytest.raises(DBAPIError) as error:
        with db_session.begin_nested():
            db_session.execute(
                text("DELETE FROM auth_audit_logs WHERE id = :id"), {"id": row.id}
            )
    assert "append-only" in str(error.value)
    assert (
        db_session.scalar(
            text("SELECT count(*) FROM auth_audit_logs WHERE id = :id"), {"id": row.id}
        )
        == 1
    )


def test_truncate_is_blocked(db_session: Session) -> None:
    _new_row(db_session)
    # A least-privileged application role is denied TRUNCATE before the trigger
    # can fire; either defence is an acceptable first-line rejection. The
    # trigger itself is verified separately with a privileged setup connection.
    with pytest.raises(DBAPIError) as error:
        with db_session.begin_nested():
            db_session.execute(text("TRUNCATE auth_audit_logs"))
    message = str(error.value).lower()
    assert "append-only" in message or "permission denied" in message


@pytest.mark.parametrize(
    "guc",
    [
        "SET LOCAL app.audit_purge = 'on'",
        "SET LOCAL app.allow_audit_purge = 'on'",
        "SET LOCAL audit_log.purge = '1'",
    ],
)
def test_session_variables_cannot_bypass_the_protection(
    db_session: Session, guc: str
) -> None:
    # The trigger has no GUC branch at all: an application connection cannot
    # talk its way past it by setting a custom parameter.
    row = _new_row(db_session)
    db_session.execute(text(guc))
    with pytest.raises(DBAPIError):
        with db_session.begin_nested():
            db_session.execute(
                text("DELETE FROM auth_audit_logs WHERE id = :id"), {"id": row.id}
            )


def test_application_role_cannot_create_a_privileged_role(test_engine: Engine) -> None:
    """The app role cannot mint a role that might bypass audit protections."""
    connection = test_engine.connect()
    transaction = connection.begin()
    try:
        with pytest.raises(DBAPIError) as error:
            connection.execute(
                text(f"CREATE ROLE audit_probe_{uuid.uuid4().hex[:8]} NOLOGIN")
            )
        assert "permission denied" in str(error.value).lower()
    finally:
        transaction.rollback()
        connection.close()


def test_append_only_rules_survive_an_explicitly_privileged_role(
    admin_engine: Engine,
) -> None:
    """The database trigger, not just table privileges, enforces append-only."""
    role = f"audit_probe_{uuid.uuid4().hex[:8]}"
    connection = admin_engine.connect()
    transaction = connection.begin()
    try:
        connection.execute(text(f"CREATE ROLE {role} NOLOGIN NOSUPERUSER"))
        connection.execute(text("GRANT USAGE ON SCHEMA " + _AUDIT_SCHEMA + " TO " + role))
        connection.execute(
            text(
                "GRANT SELECT, INSERT, UPDATE, DELETE, TRUNCATE "
                f"ON {_AUDIT_TABLE} TO {role}"
            )
        )
        audit_id = uuid.uuid4()
        connection.execute(
            text(
                "INSERT INTO " + _AUDIT_TABLE + " (id, event_type, details) "
                "VALUES (:id, 'auth.append_only.role', '{}'::jsonb)"
            ),
            {"id": audit_id},
        )
        # Everything below runs as a role that genuinely holds TRUNCATE, so a
        # denial proves the trigger fires rather than a missing privilege.
        connection.execute(text(f"SET ROLE {role}"))

        attempts = [
            (
                "UPDATE " + _AUDIT_TABLE + " SET event_type = 'x' WHERE id = :id",
                {"id": audit_id},
            ),
            ("DELETE FROM " + _AUDIT_TABLE + " WHERE id = :id", {"id": audit_id}),
            ("TRUNCATE " + _AUDIT_TABLE, {}),
        ]
        for statement, params in attempts:
            with pytest.raises(DBAPIError) as error:
                with connection.begin_nested():
                    connection.execute(text(statement), params)
            assert "append-only" in str(error.value).lower()

        with pytest.raises(DBAPIError) as purge_error:
            with connection.begin_nested():
                connection.execute(
                    text(f"SELECT {_AUDIT_PURGE}(ARRAY[:id]::uuid[])"),
                    {"id": audit_id},
                )
        assert "permission denied" in str(purge_error.value).lower()

        with pytest.raises(DBAPIError) as replication_error:
            with connection.begin_nested():
                connection.execute(
                    text("SET LOCAL session_replication_role = 'replica'")
                )
        assert "permission denied" in str(replication_error.value).lower()
    finally:
        # CREATE ROLE and the temp role are both transactional: rollback removes
        # them without touching persistent application roles or data.
        transaction.rollback()
        connection.close()
