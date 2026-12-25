"""Phase D migration safety: populated-downgrade guard and schema inventory."""

from __future__ import annotations

import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from tests.ephemeral_postgres import BACKEND_ROOT, ephemeral_test_database


def test_downgrade_refuses_to_drop_populated_brand_scopes() -> None:
    with ephemeral_test_database() as database:
        engine = create_engine(
        database.test_url,
        connect_args={
            "connect_timeout": 5,
            "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
        },
    )
        try:
            brand_id = uuid.uuid4()
            user_id = uuid.uuid4()
            with engine.begin() as connection:
                config = Config(str(BACKEND_ROOT / "alembic.ini"))
                config.attributes["connection"] = connection
                connection.execute(
                    text("INSERT INTO brands (id, name) VALUES (:id, :name)"),
                    {"id": brand_id, "name": "Downgrade guard brand"},
                )
                connection.execute(
                    text(
                        "INSERT INTO users (id, phone_e164, password_hash, status) "
                        "VALUES (:id, :phone, 'hash', 'active')"
                    ),
                    {"id": user_id, "phone": "+962790000001"},
                )
                connection.execute(
                    text(
                        "INSERT INTO brand_memberships "
                        "(id, brand_id, user_id, role_key) "
                        "VALUES (:id, :brand_id, :user_id, 'owner')"
                    ),
                    {
                        "id": uuid.uuid4(),
                        "brand_id": brand_id,
                        "user_id": user_id,
                    },
                )

                with pytest.raises(
                    RuntimeError, match="Refusing to drop non-empty brand_memberships"
                ):
                    command.downgrade(config, "f20261123cour")

                # Nothing was dropped and the revision did not move.
                assert (
                    connection.scalar(text("SELECT version_num FROM alembic_version"))
                    == "g20261124scope"
                )
                assert (
                    connection.scalar(text("SELECT count(*) FROM brand_memberships"))
                    == 1
                )
                assert (
                    connection.scalar(
                        text(
                            "SELECT count(*) FROM information_schema.tables "
                            "WHERE table_name = 'branch_opening_hour_exceptions'"
                        )
                    )
                    == 1
                )
        finally:
            engine.dispose()


def test_phase_d_schema_fks_indexes_and_guards(test_engine) -> None:
    inspector = inspect(test_engine)

    brand_columns = {
        column["name"] for column in inspector.get_columns("brand_memberships")
    }
    assert {"id", "brand_id", "user_id", "role_key"} <= brand_columns
    brand_fks = {
        (fk["referred_table"], tuple(fk["constrained_columns"]))
        for fk in inspector.get_foreign_keys("brand_memberships")
    }
    assert ("brands", ("brand_id",)) in brand_fks
    assert ("users", ("user_id",)) in brand_fks
    membership_uniques = {
        tuple(unique["column_names"])
        for unique in inspector.get_unique_constraints("brand_memberships")
    }
    assert ("brand_id", "user_id") in membership_uniques

    branch_scope_fks = {
        (fk["referred_table"], tuple(fk["constrained_columns"]))
        for fk in inspector.get_foreign_keys("brand_membership_branches")
    }
    # The composite FK is what prevents a scope row from pointing at a branch of
    # another brand; a plain branch FK would silently allow the leak.
    assert (
        "brand_memberships",
        ("brand_membership_id", "brand_id"),
    ) in branch_scope_fks
    assert ("branches", ("branch_id", "brand_id")) in branch_scope_fks
    branch_scope_pk = tuple(
        inspector.get_pk_constraint("brand_membership_branches")["constrained_columns"]
    )
    assert branch_scope_pk == ("brand_membership_id", "branch_id")

    branch_indexes = {index["name"] for index in inspector.get_indexes("branches")}
    assert "ix_branches_brand_id" in branch_indexes
    branch_uniques = {
        (unique["name"], tuple(unique["column_names"]))
        for unique in inspector.get_unique_constraints("branches")
    }
    assert ("uq_branches_id_brand", ("id", "brand_id")) in branch_uniques

    checks = {check["name"] for check in inspector.get_check_constraints("branches")}
    assert "ck_branches_temporary_closure" in checks

    exception_uniques = {
        (unique["name"], tuple(unique["column_names"]))
        for unique in inspector.get_unique_constraints("branch_opening_hour_exceptions")
    }
    assert (
        "uq_branch_opening_hour_exceptions_date",
        ("branch_id", "exception_date"),
    ) in exception_uniques
