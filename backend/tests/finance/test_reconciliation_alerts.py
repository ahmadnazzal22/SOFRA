"""Reconciliation alerts: severity, dedupe, recovery and no-secret guarantees."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.models.finance import FinanceRefund
from app.services.finance import reconciliation_alerts as alerts
from tests.finance.conftest import FinanceFixture

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)


def _status(**overrides):
    base = {
        "enabled": True,
        "running": True,
        "paused": False,
        "control_available": True,
        "control": {"paused": False, "version": 3},
        "compliance": {"total": 1, "ok": 1, "not_converged": 0, "stale": 0},
        "backoff": {"consecutive_failures": 0, "next_delay_seconds": None},
        "diagnostics": {
            "lock_release_failures": 0,
            "heartbeat_failures": 0,
            "control_read_failures": 0,
        },
        "last_report": {"status": "completed", "failure_reason": None},
    }
    base.update(overrides)
    return base


def test_healthy_scheduler_raises_no_alerts() -> None:
    assert alerts.collect_alerts(status=_status(), now=NOW) == []


def test_each_operational_condition_maps_to_a_severity() -> None:
    active = alerts.collect_alerts(
        status=_status(
            running=False,
            last_report={"status": "failed", "failure_reason": "PaymentProviderError"},
            backoff={"consecutive_failures": 3},
            diagnostics={"lock_release_failures": 2, "heartbeat_failures": 1},
            compliance={"total": 2, "ok": 0, "not_converged": 1, "stale": 1},
        ),
        now=NOW,
        stuck_refunds=1,
    )
    severities = {alert.code: alert.severity for alert in active}
    assert severities["scheduler_not_running"] == alerts.CRITICAL
    assert severities["scheduler_run_failed"] == alerts.CRITICAL
    assert severities["provider_errors_repeated"] == alerts.CRITICAL
    assert severities["refunds_stuck_processing"] == alerts.WARNING
    assert severities["advisory_lock_release_failed"] == alerts.WARNING
    assert severities["scheduler_heartbeat_failed"] == alerts.WARNING
    assert severities["scheduler_worker_stale"] == alerts.WARNING
    assert severities["scheduler_worker_not_converged"] == alerts.CRITICAL


def test_control_unavailable_and_unconfigured_provider_are_critical() -> None:
    active = alerts.collect_alerts(
        status=_status(
            control_available=False,
            last_report={
                "status": "failed",
                "failure_reason": "PaymentProviderNotConfigured",
            },
        ),
        now=NOW,
    )
    codes = {alert.code for alert in active}
    assert {"scheduler_control_unavailable", "provider_not_configured"} <= codes


def test_low_failure_count_is_a_warning_and_escalates() -> None:
    low = alerts.collect_alerts(
        status=_status(backoff={"consecutive_failures": 1}), now=NOW
    )
    assert [a.code for a in low] == ["provider_backoff_active"]

    high = alerts.collect_alerts(
        status=_status(backoff={"consecutive_failures": 5}), now=NOW
    )
    assert [a.code for a in high] == ["provider_errors_repeated"]


def test_many_stuck_refunds_escalate_to_critical() -> None:
    active = alerts.collect_alerts(
        status=_status(), now=NOW, stuck_refunds=6, stuck_threshold=5
    )
    assert active[0].code == "refunds_stuck_processing"
    assert active[0].severity == alerts.CRITICAL


def test_operator_pause_is_informational_only() -> None:
    active = alerts.collect_alerts(status=_status(paused=True), now=NOW)
    assert [alert.code for alert in active] == ["scheduler_paused"]
    assert active[0].severity == alerts.INFO


class _RecordingSink:
    def __init__(self) -> None:
        self.events: list[alerts.AlertEvent] = []

    def emit(self, event: alerts.AlertEvent) -> None:
        self.events.append(event)


def test_dispatcher_raises_once_then_resolves_once() -> None:
    sink = _RecordingSink()
    dispatcher = alerts.AlertDispatcher(sink, reminder_seconds=900)
    active = alerts.collect_alerts(status=_status(running=False), now=NOW)

    first = dispatcher.evaluate(active, now=NOW)
    assert [event.state for event in first] == ["raised"]

    second = dispatcher.evaluate(active, now=NOW + timedelta(seconds=60))
    assert second == []  # no flood for an unchanged condition

    resolved = dispatcher.evaluate(
        alerts.collect_alerts(status=_status(), now=NOW),
        now=NOW + timedelta(seconds=120),
    )
    assert [event.state for event in resolved] == ["resolved"]
    assert [event.state for event in sink.events] == ["raised", "resolved"]
    assert dispatcher.active_codes() == []


def test_dispatcher_reminds_after_the_interval() -> None:
    sink = _RecordingSink()
    dispatcher = alerts.AlertDispatcher(sink, reminder_seconds=600)
    active = alerts.collect_alerts(status=_status(running=False), now=NOW)
    dispatcher.evaluate(active, now=NOW)

    later = dispatcher.evaluate(active, now=NOW + timedelta(seconds=601))
    assert [event.state for event in later] == ["reminder"]


def test_health_reports_the_worst_severity() -> None:
    ok = alerts.health(_status(), now=NOW, dispatcher=alerts.AlertDispatcher())
    assert ok["status"] == "ok"
    assert ok["alerts"] == []

    degraded = alerts.health(
        _status(paused=True, backoff={"consecutive_failures": 1}),
        now=NOW,
        dispatcher=alerts.AlertDispatcher(),
    )
    assert degraded["status"] == "degraded"

    critical = alerts.health(
        _status(running=False), now=NOW, dispatcher=alerts.AlertDispatcher()
    )
    assert critical["status"] == "critical"


def test_alert_log_line_never_echoes_provider_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A free-text detail value cannot reach the log line."""
    dispatcher = alerts.AlertDispatcher(alerts.LoggingAlertSink())
    secret = "sk_live_9f8c customer@example.com ACC-998877"
    alert = alerts.Alert(
        "scheduler_run_failed",
        alerts.CRITICAL,
        alerts.CODES["scheduler_run_failed"][1],
        {"detail_note": secret, "reason": "PaymentProviderError", "batches": 2},
    )
    with caplog.at_level(logging.WARNING):
        dispatcher.evaluate([alert], now=NOW)
    text = caplog.text
    assert "PaymentProviderError" in text
    assert "batches=2" in text
    assert "sk_live" not in text
    assert "customer@example.com" not in text
    assert "ACC-998877" not in text


def test_stuck_refund_counting_is_read_only(
    finance_db: FinanceFixture, monkeypatch: pytest.MonkeyPatch, refund_provider
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    service = finance_db.service
    order_id = finance_db.order(total="10.000")
    intent = service.create_payment_intent(
        order_id=order_id, idempotency_key="pay.stuck", provider_code="paytabs"
    )
    service.mark_payment_captured(intent.id, "capture.stuck")
    refund_provider.status = "pending"
    requested = service.request_refund(
        payment_intent_id=intent.id,
        amount=Decimal("10.000"),
        reason="stuck fixture",
        commission_policy="keep",
        idempotency_key="refund.stuck",
    )
    service.approve_refund(requested.id)
    submitted = service.submit_refund(requested.id)
    finance_db.commit()
    assert submitted.status == "processing"

    row = finance_db.session.get(FinanceRefund, requested.id)
    row.updated_at = NOW - timedelta(hours=3)
    finance_db.commit()

    assert (
        alerts.count_stuck_refunds(
            finance_db.session, older_than_minutes=60, now=NOW
        )
        == 1
    )
    assert (
        alerts.count_stuck_refunds(
            finance_db.session, older_than_minutes=600, now=NOW
        )
        == 0
    )
    assert len(finance_db.session.new) == 0
    assert len(finance_db.session.dirty) == 0


def test_configured_sink_receives_raise_then_recovery() -> None:
    """The delivery seam proven end to end through ``health()``.

    No external provider is wired in this project, so the destination is a
    recording sink. This proves an operator-supplied ``AlertSink`` would receive
    exactly one alert and exactly one recovery, without duplicates.
    """
    sink = _RecordingSink()
    dispatcher = alerts.AlertDispatcher(sink, reminder_seconds=900)

    degraded = alerts.health(
        _status(running=False), now=NOW, dispatcher=dispatcher
    )
    assert degraded["status"] == "critical"
    assert [event["state"] for event in degraded["events"]] == ["raised"]

    recovered = alerts.health(
        _status(), now=NOW + timedelta(minutes=3), dispatcher=dispatcher
    )
    assert recovered["status"] == "ok"
    assert [event["state"] for event in recovered["events"]] == ["resolved"]

    assert [event.state for event in sink.events] == ["raised", "resolved"]
    assert sink.events[0].code == "scheduler_not_running"
    assert sink.events[0].alert.severity == alerts.CRITICAL
    assert sink.events[1].code == "scheduler_not_running"
    assert "sk_live" not in repr([event.as_dict() for event in sink.events])


def test_default_sink_is_local_only() -> None:
    """No external provider is configured: the default sink is log + metrics."""
    dispatcher = alerts.AlertDispatcher()
    assert isinstance(dispatcher.sink, alerts.LoggingAlertSink)
