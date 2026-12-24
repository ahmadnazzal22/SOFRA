"""Round-trip coverage for migration ``p20261201deliveryexc``.

Every test uses a throwaway cluster (``ephemeral_test_database``), so the
upgrade/downgrade never touches ``sofra_dev`` or a shared database. The
downgrade is proven reversible *and* proven to refuse destroying an audit trail.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any, Callable

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from tests.ephemeral_postgres import ephemeral_test_database

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REVISION = "p20261201deliveryexc"
PARENT_REVISION = "o20261127loyaltyreviewreveal"

NEW_TABLES = {
    "delivery_idempotency_keys",
    "delivery_location_exceptions",
    "delivery_failures",
    "delivery_failure_reviews",
    "delivery_gps_exceptions",
    "delivery_gps_exception_authorizations",
}


def _config() -> Config:
    return Config(str(BACKEND_ROOT / "alembic.ini"))


def _run(engine: Any, action: Callable[[Config, str], None], target: str) -> None:
    with engine.begin() as connection:
        config = _config()
        config.attributes["connection"] = connection
        action(config, target)


def _constraint_definition(engine: Any, name: str) -> str:
    with engine.connect() as connection:
        return connection.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = :name"
            ),
            {"name": name},
        ).scalar_one()


def _tables(engine: Any) -> set[str]:
    return set(inspect(engine).get_table_names())


def test_upgrade_widens_the_three_constraints_and_adds_the_six_tables() -> None:
    with ephemeral_test_database() as database:
        engine = create_engine(
            database.test_url,
            connect_args={
                "connect_timeout": 5,
                "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
            },
        )
        try:
            assert NEW_TABLES <= _tables(engine), NEW_TABLES - _tables(engine)

            assert "delivery_failed" in _constraint_definition(
                engine, "ck_orders_status"
            )
            assert "delivery_failed" in _constraint_definition(
                engine, "ck_order_deliveries_state"
            )
            for event in (
                "delivery_failed",
                "delivery_failure_reviewed",
                "delivery_location_exception",
                "delivery_gps_exception_requested",
                "delivery_gps_exception_decided",
            ):
                assert event in _constraint_definition(
                    engine, "ck_order_events_event_type"
                )

            idempotency_indexes = {
                index["name"]
                for index in inspect(engine).get_indexes("delivery_idempotency_keys")
            }
            assert "ix_delivery_idempotency_order_operation" in idempotency_indexes

            # One live exception per order is a partial unique index, not a
            # table-wide constraint, so a rejected request can be repeated.
            gps_indexes = {
                index["name"]
                for index in inspect(engine).get_indexes("delivery_gps_exceptions")
            }
            assert "uq_delivery_gps_exceptions_open_order" in gps_indexes

            # A database-level guard exists for the mandatory note as well.
            definitions = " ".join(
                _constraint_definition(engine, name)
                for name in (
                    "ck_delivery_failures_reason",
                    "ck_delivery_failures_other_requires_note",
                )
            )
            assert "customer_unreachable" in definitions
            assert "other" in definitions
        finally:
            engine.dispose()


def test_downgrade_reverses_the_revision_then_upgrades_again() -> None:
    with ephemeral_test_database() as database:
        engine = create_engine(
            database.test_url,
            connect_args={
                "connect_timeout": 5,
                "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
            },
        )
        try:
            with engine.connect() as connection:
                revision = connection.scalar(
                    text("SELECT version_num FROM alembic_version")
                )
            # This migration may no longer be the repository head once a later
            # additive migration is added; the round-trip below still proves it.
            assert revision in {
                REVISION,
                "k20261202courier",
                "q20261204oauthidentities",
                "r20261204googlelogin",
                "s20261205_admin_catalog",
                "t20261205_user_profile",
                "m20261206google_nonce",
                "n20261208useremail",
                "o20261210otpreceipt",
                "u20261211_user_username",
                "v20261211_staff_role",
                "f03866d88101",
                "t20261220testotp",
                "pw_change_req",
                "merge_pwchange_testotp",
            }

            _run(engine, command.downgrade, PARENT_REVISION)

            assert not (NEW_TABLES & _tables(engine)), NEW_TABLES & _tables(engine)
            assert "delivery_failed" not in _constraint_definition(
                engine, "ck_orders_status"
            )
            assert "delivery_failed" not in _constraint_definition(
                engine, "ck_order_deliveries_state"
            )
            assert "delivery_failure_reviewed" not in _constraint_definition(
                engine, "ck_order_events_event_type"
            )

            _run(engine, command.upgrade, "head")

            assert NEW_TABLES <= _tables(engine)
            assert "delivery_failed" in _constraint_definition(
                engine, "ck_orders_status"
            )
        finally:
            engine.dispose()


def test_downgrade_refuses_while_an_exception_trail_exists() -> None:
    with ephemeral_test_database() as database:
        engine = create_engine(
            database.test_url,
            connect_args={
                "connect_timeout": 5,
                "options": f"-c search_path={os.getenv('SOFRA_DB_SCHEMA', 'sofra_core').strip()},public",
            },
        )
        try:
            user_id = uuid.uuid4()
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "INSERT INTO users (id, phone_e164, password_hash) "
                        "VALUES (:id, :phone, :password)"
                    ),
                    {
                        "id": user_id,
                        "phone": "+962790000777",
                        "password": "not-a-real-hash",
                    },
                )
                connection.execute(
                    text(
                        "INSERT INTO delivery_gps_exception_authorizations "
                        "(user_id, reason) VALUES (:id, :reason)"
                    ),
                    {"id": user_id, "reason": "المسؤول المخوّل للاستثناءات"},
                )

            with pytest.raises(RuntimeError, match="delivery_gps_exception_"):
                _run(engine, command.downgrade, PARENT_REVISION)

            # Nothing was dropped: the refusal happens before the first DDL.
            assert NEW_TABLES <= _tables(engine)
        finally:
            engine.dispose()
