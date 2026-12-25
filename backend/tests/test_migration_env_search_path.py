"""Tests for migrations/env.py search_path handling."""
from __future__ import annotations

import sys
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture(autouse=True)
def _mock_alembic_context(monkeypatch):
    fake_context = MagicMock()
    fake_config = MagicMock()
    fake_config.config_file_name = None
    fake_config.attributes = {}
    fake_context.config = fake_config
    fake_context.is_offline_mode.return_value = False
    import alembic
    monkeypatch.setattr(alembic, "context", fake_context, raising=False)
    monkeypatch.setitem(sys.modules, "alembic.context", fake_context)
    sys.modules.pop("migrations.env", None)
    monkeypatch.setenv("SOFRA_DB_SCHEMA", "sofra_core")
    yield fake_context


def _import_env():
    import migrations.env as env_mod
    return env_mod


def _make_conn(original="sofra_core, public"):
    conn = MagicMock()
    conn.in_transaction.return_value = True
    conn.exec_driver_sql.return_value.scalar.return_value = original
    savepoint = MagicMock()
    conn.begin_nested.return_value = savepoint
    return conn, savepoint


def test_passed_connection_sets_and_restores_search_path():
    env_mod = _import_env()
    conn, savepoint = _make_conn()

    env_mod.context.config.attributes = {"connection": conn}
    with patch.object(env_mod, "_configure"):
        with patch.object(env_mod.context, "begin_transaction") as bt:
            bt.return_value.__enter__ = MagicMock(return_value=None)
            bt.return_value.__exit__ = MagicMock(return_value=False)
            with patch.object(env_mod.context, "run_migrations"):
                env_mod.run_migrations_online()

    calls = [str(c) for c in conn.exec_driver_sql.call_args_list]
    assert any('SET search_path TO "sofra_core", public' in c for c in calls)
    # restore uses set_config with a real bind parameter (value passed as param, not interpolated)
    restore_calls = [c for c in conn.exec_driver_sql.call_args_list if "set_config('search_path'" in str(c)]
    assert restore_calls, "restore set_config not called"
    assert restore_calls[0].args[1] == ("sofra_core, public",), "bind param not passed"
    # set_config SQL itself must not contain the value
    assert "sofra_core, public" not in restore_calls[0].args[0]


def test_passed_connection_rollback_on_failure_then_restore():
    env_mod = _import_env()
    conn, savepoint = _make_conn()

    env_mod.context.config.attributes = {"connection": conn}
    with patch.object(env_mod, "_configure"):
        with patch.object(env_mod.context, "begin_transaction") as bt:
            bt.return_value.__enter__ = MagicMock(return_value=None)
            bt.return_value.__exit__ = MagicMock(return_value=False)
            with patch.object(env_mod.context, "run_migrations", side_effect=RuntimeError("boom")):
                with pytest.raises(RuntimeError) as ei:
                    env_mod.run_migrations_online()
    assert str(ei.value) == "boom"
    # savepoint rolled back, not the caller's transaction
    assert savepoint.rollback.called
    assert not conn.rollback.called
    # restore attempted via set_config bind param
    assert any("set_config('search_path', %s, false)" in str(c) for c in conn.exec_driver_sql.call_args_list)


def test_restore_failure_does_not_mask_original_exception():
    env_mod = _import_env()
    conn, savepoint = _make_conn()
    # make restore (set_config) raise
    def side_effect(sql, params=None):
        m = MagicMock()
        if "set_config" in str(sql):
            raise RuntimeError("restore failed")
        m.scalar.return_value = "sofra_core, public"
        return m
    conn.exec_driver_sql.side_effect = side_effect

    env_mod.context.config.attributes = {"connection": conn}
    with patch.object(env_mod, "_configure"):
        with patch.object(env_mod.context, "begin_transaction") as bt:
            bt.return_value.__enter__ = MagicMock(return_value=None)
            bt.return_value.__exit__ = MagicMock(return_value=False)
            with patch.object(env_mod.context, "run_migrations", side_effect=RuntimeError("orig")):
                with pytest.raises(RuntimeError) as ei:
                    env_mod.run_migrations_online()
    assert str(ei.value) == "orig"


def _make_conn_no_txn(original="sofra_core, public"):
    conn = MagicMock()
    conn.in_transaction.return_value = False
    conn.exec_driver_sql.return_value.scalar.return_value = original
    return conn


def test_no_external_transaction_owns_and_rolls_back_on_failure():
    env_mod = _import_env()
    conn = _make_conn_no_txn()

    env_mod.context.config.attributes = {"connection": conn}
    with patch.object(env_mod, "_configure"):
        with patch.object(env_mod.context, "begin_transaction") as bt:
            bt.return_value.__enter__ = MagicMock(return_value=None)
            bt.return_value.__exit__ = MagicMock(return_value=False)
            with patch.object(env_mod.context, "run_migrations", side_effect=RuntimeError("boom")):
                with pytest.raises(RuntimeError) as ei:
                    env_mod.run_migrations_online()
    assert str(ei.value) == "boom"
    # no savepoint (none created), owned connection rolled back
    assert not conn.begin_nested.called
    assert conn.rollback.called
    # restore attempted
    assert any("set_config('search_path', %s, false)" in str(c) for c in conn.exec_driver_sql.call_args_list)


def test_restore_failure_propagates_on_success():
    env_mod = _import_env()
    conn, savepoint = _make_conn()
    # make restore (set_config) raise on the success path

    def side_effect(sql, params=None):
        if "set_config" in str(sql):
            raise RuntimeError("restore failed")
        m = MagicMock()
        m.scalar.return_value = "sofra_core, public"
        return m

    conn.exec_driver_sql.side_effect = side_effect

    env_mod.context.config.attributes = {"connection": conn}
    with patch.object(env_mod, "_configure"):
        with patch.object(env_mod.context, "begin_transaction") as bt:
            bt.return_value.__enter__ = MagicMock(return_value=None)
            bt.return_value.__exit__ = MagicMock(return_value=False)
            with patch.object(env_mod.context, "run_migrations"):
                with pytest.raises(RuntimeError) as ei:
                    env_mod.run_migrations_online()
    assert str(ei.value) == "restore failed"

    env_mod = _import_env()
    fake_conn = MagicMock()
    fake_conn.exec_driver_sql.return_value.scalar.return_value = "public"
    fake_engine = MagicMock()
    fake_engine.connect.return_value.__enter__.return_value = fake_conn
    fake_engine.dispose = MagicMock()

    env_mod.context.config.attributes = {"connection": None}
    with patch("migrations.env.get_database_url", return_value="postgresql://x"), \
         patch("migrations.env.create_engine", return_value=fake_engine):
        with patch.object(env_mod, "_configure"):
            with patch.object(env_mod.context, "begin_transaction") as bt:
                bt.return_value.__enter__ = MagicMock(return_value=None)
                bt.return_value.__exit__ = MagicMock(return_value=False)
                with patch.object(env_mod.context, "run_migrations"):
                    env_mod.run_migrations_online()

    assert any('SET search_path TO "sofra_core", public' in str(c) for c in fake_conn.exec_driver_sql.call_args_list)


def test_caller_transaction_not_corrupted_on_success():
    env_mod = _import_env()
    conn, savepoint = _make_conn()

    env_mod.context.config.attributes = {"connection": conn}
    with patch.object(env_mod, "_configure"):
        with patch.object(env_mod.context, "begin_transaction") as bt:
            bt.return_value.__enter__ = MagicMock(return_value=None)
            bt.return_value.__exit__ = MagicMock(return_value=False)
            with patch.object(env_mod.context, "run_migrations"):
                env_mod.run_migrations_online()

def test_no_external_transaction_success_restores_search_path():
    env_mod = _import_env()
    conn = _make_conn_no_txn()

    env_mod.context.config.attributes = {"connection": conn}
    with patch.object(env_mod, "_configure"):
        with patch.object(env_mod.context, "begin_transaction") as bt:
            bt.return_value.__enter__ = MagicMock(return_value=None)
            bt.return_value.__exit__ = MagicMock(return_value=False)
            with patch.object(env_mod.context, "run_migrations"):
                env_mod.run_migrations_online()

    assert not conn.begin_nested.called
    assert not conn.rollback.called
    restore_calls = [c for c in conn.exec_driver_sql.call_args_list if "set_config('search_path'" in str(c)]
    assert restore_calls, "restore set_config not called on success"
    assert restore_calls[0].args[1] == ("sofra_core, public",), "bind param not passed"

    env_mod = _import_env()
    fake_conn = MagicMock()
    fake_conn.exec_driver_sql.return_value.scalar.return_value = "public"
    fake_engine = MagicMock()
    fake_engine.connect.return_value.__enter__.return_value = fake_conn
    fake_engine.dispose = MagicMock()

    env_mod.context.config.attributes = {"connection": None}
    with patch("migrations.env.get_database_url", return_value="postgresql://x"), \
         patch("migrations.env.create_engine", return_value=fake_engine):
        with patch.object(env_mod, "_configure"):
            with patch.object(env_mod.context, "begin_transaction") as bt:
                bt.return_value.__enter__ = MagicMock(return_value=None)
                bt.return_value.__exit__ = MagicMock(return_value=False)
                with patch.object(env_mod.context, "run_migrations"):
                    env_mod.run_migrations_online()

    assert any('SET search_path TO "sofra_core", public' in str(c) for c in fake_conn.exec_driver_sql.call_args_list)

def test_create_engine_path_sets_search_path():
    env_mod = _import_env()
    fake_conn = MagicMock()
    fake_conn.exec_driver_sql.return_value.scalar.return_value = "public"
    fake_engine = MagicMock()
    fake_engine.connect.return_value.__enter__.return_value = fake_conn
    fake_engine.dispose = MagicMock()

    env_mod.context.config.attributes = {"connection": None}
    with patch("migrations.env.get_database_url", return_value="postgresql://x"), \
         patch("migrations.env.create_engine", return_value=fake_engine):
        with patch.object(env_mod, "_configure"):
            with patch.object(env_mod.context, "begin_transaction") as bt:
                bt.return_value.__enter__ = MagicMock(return_value=None)
                bt.return_value.__exit__ = MagicMock(return_value=False)
                with patch.object(env_mod.context, "run_migrations"):
                    env_mod.run_migrations_online()

    assert any('SET search_path TO "sofra_core", public' in str(c) for c in fake_conn.exec_driver_sql.call_args_list)
