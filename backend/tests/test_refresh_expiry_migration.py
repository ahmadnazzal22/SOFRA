"""H-01 migration shape on PostgreSQL: columns, defaults, CHECK and head.

Runs against the session's disposable cluster only. It asserts the working
tree's ``n20261223_refresh_session_expiry`` is applied to ``sofra_core`` and that
the schema enforces the bounded session lifetime at the database level.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.engine import Engine

EXPECTED_HEAD = "refresh_expiry"


def test_alembic_head_is_the_refresh_expiry_revision(test_engine: Engine) -> None:
    with test_engine.connect() as connection:
        version = connection.scalar(text("SELECT version_num FROM alembic_version"))
    assert version == EXPECTED_HEAD


def test_refresh_sessions_have_bounded_expiry_columns(test_engine: Engine) -> None:
    with test_engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT column_name, is_nullable, column_default "
                "FROM information_schema.columns "
                "WHERE table_schema = 'sofra_core' "
                "AND table_name = 'refresh_sessions' "
                "AND column_name IN ('expires_at', 'last_used_at')"
            )
        ).all()
    columns = {name: (nullable, default) for name, nullable, default in rows}
    assert set(columns) == {"expires_at", "last_used_at"}
    for nullable, default in columns.values():
        assert nullable == "NO"
        assert default  # a server default exists
    assert "30 days" in columns["expires_at"][1]
    assert "now()" in columns["last_used_at"][1]


def test_expiry_check_constraint_is_valid_and_enforced(test_engine: Engine) -> None:
    from sqlalchemy.exc import IntegrityError

    with test_engine.connect() as connection:
        definition, validated = connection.execute(
            text(
                "SELECT pg_get_constraintdef(oid), convalidated "
                "FROM pg_constraint "
                "WHERE conname = 'ck_refresh_sessions_expiry_after_creation' "
                "AND conrelid = 'sofra_core.refresh_sessions'::regclass"
            )
        ).one()
        connection.execute(text("SAVEPOINT expiry_probe"))
        try:
            user_id = connection.scalar(
                text(
                    "INSERT INTO sofra_core.users "
                    "(id, phone_e164, password_hash, status, phone_verified_at) "
                    "VALUES (gen_random_uuid(), '+962790000123', "
                    "'not-a-real-hash', 'active', now()) "
                    "RETURNING id"
                )
            )
            with pytest.raises(IntegrityError) as error:
                connection.execute(
                    text(
                        "INSERT INTO sofra_core.refresh_sessions "
                        "(id, user_id, created_at, expires_at, last_used_at) "
                        "VALUES (gen_random_uuid(), :user, now(), "
                        "now() - INTERVAL '1 second', now())"
                    ),
                    {"user": user_id},
                )
            # The database rejects an already-expired row, not just the service.
            assert "ck_refresh_sessions_expiry_after_creation" in str(error.value)
        finally:
            connection.execute(text("ROLLBACK TO SAVEPOINT expiry_probe"))
    assert validated is True
    assert "expires_at > created_at" in definition
