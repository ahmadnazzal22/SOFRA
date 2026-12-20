"""Regression guards for SQL identifier interpolation and destructive rollbacks."""

from __future__ import annotations

import ast
import importlib.util
import logging
from pathlib import Path

from sqlalchemy import inspect

# Created during collection, before the session-scoped Alembic setup runs.
_APP_LOGGER = logging.getLogger("sofra.migration_logger_regression")

_ROOT = Path(__file__).resolve().parents[1]
_MIGRATIONS_DIR = _ROOT / "migrations" / "versions"


def test_alembic_setup_does_not_disable_application_loggers(
    isolated_test_database,
) -> None:
    """In-process migration setup must not disable loggers imported by tests.

    ``fileConfig`` defaults to ``disable_existing_loggers=True``; Alembic now
    passes ``False`` so assistant runtime logs remain visible to caplog after
    the disposable test database is migrated.
    """

    assert isolated_test_database.test_url.endswith("/sofra_test")
    assert _APP_LOGGER.disabled is False
    assert logging.getLogger("app.services.assistant_runtime").disabled is False


def _all_migrations() -> list[Path]:
    paths = sorted(_MIGRATIONS_DIR.glob("*.py"))
    # Guard against a vacuous pass if the versions directory is moved or hidden.
    assert len(paths) >= 13, f"expected the full migration chain, found {len(paths)}"
    return paths


def _safe_sql_interpolation(value: ast.AST) -> bool:
    """Only constant identifiers or reviewed escaper helpers may be interpolated."""
    if isinstance(value, ast.Name):
        return value.id == "table" or value.id.isupper()
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name):
        return value.func.id in {"_sql_string", "_permission_id"}
    return False


def test_every_migration_avoid_interpolated_sql() -> None:
    """Scan the whole Alembic chain, not a hand-picked subset (F-8).

    ``sa.text()`` must never receive an f-string. ``op.execute()`` f-strings are
    allowed only for DDL identifiers drawn from module constants, the constant
    ``table`` loop variable, or the reviewed ``_sql_string``/``_permission_id``
    escaper helpers.
    """
    for path in _all_migrations():
        # ``utf-8-sig`` tolerates a byte-order mark: one legacy revision in the
        # chain starts with U+FEFF, and the scan must still reach its contents
        # rather than fail on the first byte.
        source = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source, filename=str(path))
        relative = path.relative_to(_ROOT).as_posix()

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(
                node.func, ast.Attribute
            ):
                continue
            if not isinstance(node.func.value, ast.Name):
                continue
            if node.func.value.id not in {"sa", "op"}:
                continue

            for argument in node.args:
                if node.func.value.id == "sa" and node.func.attr == "text":
                    assert not any(
                        isinstance(part, ast.JoinedStr) for part in ast.walk(argument)
                    ), f"{relative}:{node.lineno} interpolates sa.text SQL"
                if node.func.value.id == "op" and node.func.attr == "execute":
                    for part in ast.walk(argument):
                        if not isinstance(part, ast.FormattedValue):
                            continue
                        assert _safe_sql_interpolation(part.value), (
                            f"{relative}:{node.lineno} interpolates op.execute SQL "
                            "from a non-constant value"
                        )


def _finance_migration_module():
    path = _MIGRATIONS_DIR / "e20261121_finance_core.py"
    spec = importlib.util.spec_from_file_location(
        "e20261121_finance_core_guard_test", path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _webhook_retry_migration_module():
    path = _MIGRATIONS_DIR / "i20261126_webhook_retry.py"
    spec = importlib.util.spec_from_file_location(
        "i20261126_webhook_retry_guard_test", path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_finance_migration_matches_model_constraints(test_engine) -> None:
    """The disposable migrated DB must carry every finance guard in the model."""
    inspector = inspect(test_engine)
    chart_checks = {
        item["name"]
        for item in inspector.get_check_constraints("finance_chart_accounts")
    }
    assert {
        "ck_finance_chart_type",
        "ck_finance_chart_code",
        "ck_finance_chart_currency",
    } <= chart_checks

    period_checks = {
        item["name"] for item in inspector.get_check_constraints("finance_periods")
    }
    assert {
        "ck_finance_period_range",
        "ck_finance_period_status",
    } <= period_checks

    webhook_indexes = {
        item["name"] for item in inspector.get_indexes("finance_webhook_events")
    }
    assert "ix_finance_webhook_intent" in webhook_indexes


def test_finance_downgrade_refuses_to_destroy_persisted_data(monkeypatch) -> None:
    """The finance rollback must fail closed when any finance table has rows."""
    module = _finance_migration_module()

    class _Bind:
        def scalar(self, _statement) -> object:
            return 1  # a row exists

    class _Op:
        def get_bind(self) -> _Bind:
            return _Bind()

        def execute(self, *_args, **_kwargs):
            raise AssertionError("downgrade touched the database before the guard")

        def drop_table(self, *_args, **_kwargs):
            raise AssertionError("downgrade dropped a table before the guard")

    class _Context:
        @staticmethod
        def is_offline_mode() -> bool:
            return False

    monkeypatch.setattr(module, "op", _Op())
    monkeypatch.setattr(module, "context", _Context())
    monkeypatch.setattr(module, "_assert_downgrade_safe", module._assert_downgrade_safe)

    try:
        module.downgrade()
    except RuntimeError as error:
        assert "persisted finance data" in str(error)
    else:
        raise AssertionError("downgrade did not refuse to destroy finance data")


def test_webhook_retry_migration_is_additive_and_guarded() -> None:
    """The retry revision extends the head and refuses to discard retry state."""
    module = _webhook_retry_migration_module()
    assert module.revision == "i20261126whook"
    assert module.down_revision == "h20261125int"

    source = module.__spec__.origin and Path(module.__spec__.origin).read_text(
        encoding="utf-8"
    )
    assert source is not None
    upgrade_source = source.split("def upgrade() -> None:", 1)[1].split(
        "def _assert_downgrade_safe()", 1
    )[0]
    downgrade_source = source.split("def downgrade() -> None:", 1)[1]
    for forbidden in ("INSERT INTO", "DELETE FROM", "DROP TABLE", "DROP COLUMN"):
        assert forbidden not in upgrade_source.upper()
    assert "drop_column(" in downgrade_source
    assert "Refusing to drop non-empty webhook retry columns" in source

    class _Bind:
        def scalar(self, _statement) -> object:
            return 1  # a retained body/retry claim exists

    class _Op:
        def get_bind(self) -> _Bind:
            return _Bind()

        def drop_index(self, *_args, **_kwargs):
            raise AssertionError("downgrade dropped an index before the guard")

        def drop_column(self, *_args, **_kwargs):
            raise AssertionError("downgrade dropped a column before the guard")

    class _Context:
        @staticmethod
        def is_offline_mode() -> bool:
            return False

    monkeypatch_op = module.op
    monkeypatch_context = module.context
    module.op = _Op()  # type: ignore[assignment]
    module.context = _Context()  # type: ignore[assignment]
    try:
        module.downgrade()
    except RuntimeError as error:
        assert "retry columns" in str(error)
    else:
        raise AssertionError("webhook retry downgrade did not guard retry state")
    finally:
        module.op = monkeypatch_op  # type: ignore[assignment]
        module.context = monkeypatch_context  # type: ignore[assignment]
