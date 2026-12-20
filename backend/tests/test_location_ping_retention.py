"""Retention of courier GPS breadcrumbs.

The purge tool deletes only expired pings; these tests pin that boundary: what
counts as expired, that a dry run deletes nothing, that the delivery's own
figures survive, and that a negative window is refused instead of deleting
everything.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models.delivery import OrderDelivery, OrderLocationPing
from app.scripts.seed_global_roles import seed_global_roles
from tests.test_delivery_tracking import _trip

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import purge_location_pings as retention  # noqa: E402

NOW = datetime.now(timezone.utc)


@pytest.fixture
def session(test_engine) -> Generator[Session, None, None]:
    """A transactional session against the disposable test database."""
    connection = test_engine.connect()
    transaction = connection.begin()
    db = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        assert db.scalar(text("SELECT current_database()")) == "sofra_test"
        seed_global_roles(db)
        yield db
    finally:
        db.close()
        transaction.rollback()
        connection.close()


def _ping(
    db: Session,
    *,
    order_id,
    courier_id,
    received_at: datetime,
    cumulative_m: int = 0,
) -> OrderLocationPing:
    ping = OrderLocationPing(
        order_id=order_id,
        courier_id=courier_id,
        latitude=Decimal("32.0728000"),
        longitude=Decimal("36.0880000"),
        accuracy_m=Decimal("8.00"),
        segment_distance_m=0,
        cumulative_distance_m=cumulative_m,
        recorded_at=received_at,
        received_at=received_at,
    )
    db.add(ping)
    return ping


def _seeded(db: Session):
    order, _customer, courier, _lat, _lon = _trip(db)
    delivery = db.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert delivery is not None
    delivery.cumulative_distance_m = 1_234
    db.flush()
    old = [
        _ping(
            db,
            order_id=order.id,
            courier_id=courier.id,
            received_at=NOW - timedelta(days=days),
            cumulative_m=100 * days,
        )
        for days in (200, 120, 91)
    ]
    fresh = _ping(
        db,
        order_id=order.id,
        courier_id=courier.id,
        received_at=NOW - timedelta(days=1),
        cumulative_m=1_234,
    )
    db.flush()
    return order, delivery, old, fresh


def test_the_default_window_is_bounded_and_not_zero() -> None:
    assert 30 <= retention.DEFAULT_RETENTION_DAYS <= 365
    assert retention.DEFAULT_BATCH_SIZE > 0


def test_only_pings_older_than_the_window_are_expired(session: Session) -> None:
    order, _delivery, old, fresh = _seeded(session)

    plan = retention.plan_purge(session, retention_days=90)

    assert plan.expired_pings == 3
    assert plan.expired_orders == 1
    assert plan.oldest_received_at is not None
    # The plan describes the same rows the purge would remove.
    assert all(ping.received_at < NOW - timedelta(days=90) for ping in old)
    assert fresh.received_at > NOW - timedelta(days=90)
    assert order.id is not None


def test_a_dry_run_deletes_nothing(session: Session) -> None:
    _seeded(session)

    plan = retention.purge_expired(session, retention_days=90, apply=False)

    assert plan.applied is False
    assert plan.deleted_pings == 0
    assert session.scalar(select(func.count(OrderLocationPing.id))) == 4


def test_applying_removes_exactly_the_expired_rows(session: Session) -> None:
    order, delivery, _old, fresh = _seeded(session)

    plan = retention.purge_expired(session, retention_days=90, batch_size=2, apply=True)

    assert plan.applied is True
    assert plan.deleted_pings == 3
    remaining = session.scalars(select(OrderLocationPing.id)).all()
    assert remaining == [fresh.id]
    # Delivery history stays correct: the purge removes only breadcrumbs.
    stored = session.scalar(
        select(OrderDelivery).where(OrderDelivery.order_id == order.id)
    )
    assert stored is not None
    assert stored.cumulative_distance_m == delivery.cumulative_distance_m


def test_batching_deletes_every_expired_row(session: Session) -> None:
    _seeded(session)

    plan = retention.purge_expired(session, retention_days=90, batch_size=1, apply=True)

    assert plan.deleted_pings == 3
    assert session.scalar(select(func.count(OrderLocationPing.id))) == 1


def test_a_negative_window_is_refused_before_any_delete(session: Session) -> None:
    _seeded(session)

    with pytest.raises(ValueError):
        retention.purge_expired(session, retention_days=-1, apply=True)

    assert session.scalar(select(func.count(OrderLocationPing.id))) == 4


def test_the_cli_refuses_a_negative_window_without_touching_a_database() -> None:
    # Argument validation happens before any connection is opened, so this
    # works with no database configured: an operator cannot delete everything
    # by mistyping the window.
    with pytest.raises(SystemExit) as refused:
        retention.main(["--retention-days", "-1", "--apply"])

    assert refused.value.code == 2


def test_apply_requires_naming_the_connected_database() -> None:
    # An operator who types --apply without naming the database is refused, so a
    # copy-pasted command cannot purge whatever DATABASE_URL happens to hold.
    with pytest.raises(RuntimeError, match="confirm-database"):
        retention.check_environment("sofra_dev", None)

    with pytest.raises(RuntimeError, match="confirm-database"):
        retention.check_environment("sofra_dev", "sofra_test")

    retention.check_environment("sofra_dev", "sofra_dev")


def test_protected_maintenance_databases_are_never_purged() -> None:
    for name in retention.PROTECTED_DATABASES:
        with pytest.raises(RuntimeError, match="protected"):
            retention.check_environment(name, name)


def test_the_cli_refuses_apply_without_a_database_confirmation() -> None:
    with pytest.raises(SystemExit) as refused:
        retention.main(["--apply"])

    assert refused.value.code == 2


def test_the_connected_database_is_read_from_the_session(session: Session) -> None:
    assert retention.connected_database(session) == "sofra_test"
    retention.check_environment(retention.connected_database(session), "sofra_test")


def test_committing_each_batch_removes_the_same_rows(session: Session) -> None:
    _seeded(session)

    plan = retention.purge_expired(
        session, retention_days=90, batch_size=1, apply=True, commit_each_batch=True
    )

    assert plan.deleted_pings == 3
    assert session.scalar(select(func.count(OrderLocationPing.id))) == 1


def test_a_batch_that_deletes_nothing_aborts_instead_of_looping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = retention.PurgePlan(
        retention_days=90,
        cutoff="2026-01-01T00:00:00+00:00",
        expired_pings=1,
        expired_orders=1,
        oldest_received_at="2025-01-01T00:00:00+00:00",
        newest_expired_at="2025-06-01T00:00:00+00:00",
        batch_size=10,
    )
    monkeypatch.setattr(retention, "plan_purge", lambda *a, **k: plan)

    class _Selected:
        def all(self):
            return ["ping-id"]

    class _Deleted:
        rowcount = 0

    class _BlockedSession:
        def scalars(self, *_args, **_kwargs):
            return _Selected()

        def execute(self, *_args, **_kwargs):
            return _Deleted()

        def flush(self) -> None:
            raise AssertionError("nothing was deleted, so nothing should flush")

        def commit(self) -> None:
            raise AssertionError("nothing was deleted, so nothing should commit")

    with pytest.raises(RuntimeError, match="deleted none"):
        retention.purge_expired(
            _BlockedSession(),  # type: ignore[arg-type]
            retention_days=90,
            apply=True,
            commit_each_batch=True,
        )


def test_a_run_that_dies_after_a_batch_resumes_on_the_next_attempt(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seeded(session)
    real_commit = session.commit
    calls = {"count": 0}

    def commit_then_crash() -> None:
        calls["count"] += 1
        real_commit()
        if calls["count"] == 1:
            raise RuntimeError("simulated crash after the first committed batch")

    monkeypatch.setattr(session, "commit", commit_then_crash)
    with pytest.raises(RuntimeError, match="simulated crash"):
        retention.purge_expired(
            session,
            retention_days=90,
            batch_size=1,
            apply=True,
            commit_each_batch=True,
        )

    # The first batch is durable; nothing else was lost or double counted.
    assert session.scalar(select(func.count(OrderLocationPing.id))) == 3

    monkeypatch.undo()
    resumed = retention.purge_expired(
        session,
        retention_days=90,
        batch_size=1,
        apply=True,
        commit_each_batch=True,
    )

    assert resumed.deleted_pings == 2
    assert session.scalar(select(func.count(OrderLocationPing.id))) == 1


def test_a_second_run_finds_nothing_left(session: Session) -> None:
    _seeded(session)

    plan = retention.purge_expired(session, retention_days=90, apply=True)

    assert plan.expired_pings == plan.deleted_pings
    assert retention.plan_purge(session, retention_days=90).expired_pings == 0


def test_the_scheduled_delete_cannot_arm_itself() -> None:
    """A destructive timer needs two deliberate operator actions.

    ``systemctl enable --now *.timer`` is muscle memory. If the apply timer had
    an ``[Install]`` section that would arm deletion on a production host by
    habit; and even if it is started by hand, the unit stays inert until the
    opt-in marker file exists.
    """
    deploy = Path(__file__).resolve().parents[1] / "deploy" / "purge"
    apply_timer = (deploy / "sofra-purge-pings-apply.timer").read_text(encoding="utf-8")
    apply_service = (deploy / "sofra-purge-pings-apply.service").read_text(
        encoding="utf-8"
    )
    report_timer = (deploy / "sofra-purge-pings.timer").read_text(encoding="utf-8")

    # Section headers, not the explanatory comment that names the section.
    apply_sections = {line.strip() for line in apply_timer.splitlines()}
    assert "[Install]" not in apply_sections
    assert "ConditionPathExists=/etc/sofra/purge-apply.enabled" in apply_service
    assert "--apply" in apply_service
    # The safe, non-deleting timer is meant to be enabled normally.
    assert "WantedBy=timers.target" in report_timer


def test_both_documented_cli_forms_start() -> None:
    """The systemd units call `-m`; operators copy the plain script path.

    Both must reach argparse. A direct invocation used to die with
    ``ModuleNotFoundError: app`` before doing anything, which would have failed
    the scheduled purge silently at 03:00.
    """
    backend_root = Path(__file__).resolve().parents[1]
    commands = (
        [sys.executable, str(backend_root / "scripts" / "purge_location_pings.py")],
        [sys.executable, "-m", "scripts.purge_location_pings"],
    )

    for command in commands:
        result = subprocess.run(
            [*command, "--help"],
            cwd=backend_root,
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        assert result.returncode == 0, (command, result.stderr)
        assert "--confirm-database" in result.stdout
