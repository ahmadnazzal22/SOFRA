"""Operational alerts for the finance reconciliation scheduler.

There is no notification provider in this project and no paid service was
introduced. This module defines one small, testable integration seam
(:class:`AlertSink`) plus the default sink, which writes a structured log line
and updates Prometheus gauges already exposed by ``/metrics``. An operator can
therefore alert on it with whatever the deployment already scrapes, and can plug
a real sink (chat, pager) without touching money code.

What is monitored
-----------------
* the scheduler thread is not running although the feature is enabled;
* a run failed, or the provider raised ``PaymentProviderNotConfigured``;
* consecutive provider failures (``backoff.consecutive_failures > 0``), with a
  separate severity once the failure count crosses the escalation threshold;
* refunds that stay in ``processing`` past the operational threshold;
* advisory-lock release failures, heartbeat failures and control-read failures;
* a worker that has not converged on the central pause, or whose heartbeat is
  stale (crashed / partitioned / never started).

Noise control
-------------
Alerts are stateful: an alert is emitted when it *starts*, reminded at most once
per interval while it persists, and a single recovery event is emitted when it
clears. Nothing is emitted twice for the same state change.

Safety
------
Only codes, severities, counts, durations and exception *class names* are
recorded. No provider reference, amount, customer field, key or token is ever
part of an alert, a log line or a gauge label.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Iterable, Protocol
from urllib.parse import urlparse

import httpx
from prometheus_client import Counter, Gauge
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.finance import FinanceRefund
from app.services.finance import scheduler_control

logger = logging.getLogger(__name__)

CRITICAL = "critical"
WARNING = "warning"
INFO = "info"

SEVERITY_ORDER = {INFO: 0, WARNING: 1, CRITICAL: 2}

# Alert codes and their fixed severity. Fixed codes keep label cardinality low.
CODES: dict[str, tuple[str, str]] = {
    "scheduler_control_unavailable": (
        CRITICAL,
        "The central scheduler control state cannot be read.",
    ),
    "scheduler_not_running": (
        CRITICAL,
        "The reconciliation scheduler is enabled but its thread is not running.",
    ),
    "scheduler_run_failed": (
        CRITICAL,
        "The last reconciliation sweep failed.",
    ),
    "scheduler_paused": (
        INFO,
        "Scheduled reconciliation sweeps are paused by an operator.",
    ),
    "provider_not_configured": (
        CRITICAL,
        "The payment provider is not configured; reconciliation cannot verify.",
    ),
    "provider_errors_repeated": (
        CRITICAL,
        "Reconciliation keeps failing against the payment provider.",
    ),
    "provider_backoff_active": (
        WARNING,
        "Reconciliation failures are backing off the schedule.",
    ),
    "refunds_stuck_processing": (
        WARNING,
        "Refunds have been in processing longer than the operational threshold.",
    ),
    "advisory_lock_release_failed": (
        WARNING,
        "The reconciliation advisory lock could not be released cleanly.",
    ),
    "scheduler_heartbeat_failed": (
        WARNING,
        "A worker could not record its heartbeat.",
    ),
    "scheduler_control_read_failed": (
        CRITICAL,
        "A scheduled sweep was skipped because the control state was unreadable.",
    ),
    "scheduler_worker_stale": (
        WARNING,
        "A scheduler worker has stopped heartbeating.",
    ),
    "scheduler_worker_not_converged": (
        CRITICAL,
        "A scheduler worker has not observed the current control state.",
    ),
}

DEFAULT_REMINDER_SECONDS = 900
DEFAULT_ESCALATION_THRESHOLD = 3
DEFAULT_STUCK_REFUND_MINUTES = 60
# Bounded read: the alert only needs a count, never a full refund scan.
_STUCK_SCAN_LIMIT = 1000


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class Alert:
    code: str
    severity: str
    summary: str
    detail: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "summary": self.summary,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True)
class AlertEvent:
    """``raised``/``reminder``/``resolved`` for one alert code."""

    state: str
    alert: Alert
    occurred_at: datetime

    @property
    def code(self) -> str:
        return self.alert.code

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "occurred_at": self.occurred_at.isoformat(),
            **self.alert.as_dict(),
        }


# ntfy (and compatible servers) accept message parameters as HTTP headers when
# the body is posted to a topic URL, so no extra configuration is needed beyond
# the URL and the access token. Values here are code-owned constants only:
# never a provider reference, amount or customer field.
_NTFY_PRIORITY = {CRITICAL: "5", WARNING: "3", INFO: "2"}
_NTFY_TAGS = {
    CRITICAL: "rotating_light",
    WARNING: "warning",
    INFO: "information_source",
}
_NTFY_TITLE_LIMIT = 200


def ntfy_headers(event: AlertEvent) -> dict[str, str]:
    """Headers that turn a webhook POST into a readable phone notification.

    A plain JSON receiver ignores them; an ntfy topic URL uses them for the
    notification title, urgency and icon. ``X-Message`` is a short human line
    while the JSON body stays authoritative for machine consumers.
    """
    severity = event.alert.severity
    return {
        "X-Title": f"SOFRA finance: {event.alert.summary}"[: _NTFY_TITLE_LIMIT],
        "X-Priority": _NTFY_PRIORITY.get(severity, "3"),
        "X-Tags": _NTFY_TAGS.get(severity, "warning"),
        "X-Message": f"{event.state}: {event.code} ({severity})",
    }


class AlertSink(Protocol):
    """Integration seam: replace or extend without touching money code."""

    def emit(self, event: AlertEvent) -> None: ...


WEBHOOK_URL_VARIABLE = "SOFRA_ALERT_WEBHOOK_URL"
WEBHOOK_TOKEN_VARIABLE = "SOFRA_ALERT_WEBHOOK_TOKEN"
WEBHOOK_TIMEOUT_VARIABLE = "SOFRA_ALERT_WEBHOOK_TIMEOUT_SECONDS"
DEFAULT_WEBHOOK_TIMEOUT_SECONDS = 5.0
WEBHOOK_PAYLOAD_SCHEMA = 1
WEBHOOK_SOURCE = "sofra.finance.reconciliation"
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _validated_webhook_url(url: str) -> str:
    """Accept http(s) only: no credentials, no plain http off the machine.

    A webhook URL frequently embeds a token, so it is never logged; the
    validation failure messages describe the rule, never the value.
    """
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("An alert webhook URL must be an absolute http(s) URL.")
    if parsed.username or parsed.password:
        raise ValueError("Credentials embedded in the webhook URL are not allowed.")
    if parsed.scheme == "http" and parsed.hostname not in _LOOPBACK_HOSTS:
        raise ValueError(
            "Plain http is only allowed for a loopback alert receiver; use https."
        )
    return url


class WebhookAlertSink:
    """Deliver each alert event as JSON to an operator-configured endpoint.

    Intentionally minimal: one bounded request, no retries (the dispatcher
    already owns reminders and recovery), no queue, no stored payloads. A failed
    delivery never raises into the scheduler or a health request, and neither
    the URL nor the token is ever logged.
    """

    def __init__(
        self,
        url: str,
        *,
        token: str = "",
        timeout: float = DEFAULT_WEBHOOK_TIMEOUT_SECONDS,
    ) -> None:
        self._url = _validated_webhook_url(url.strip())
        self._token = token.strip()
        self._timeout = max(0.5, min(float(timeout), 30.0))

    def payload(self, event: AlertEvent) -> dict[str, Any]:
        return {
            "schema": WEBHOOK_PAYLOAD_SCHEMA,
            "source": WEBHOOK_SOURCE,
            **event.as_dict(),
        }

    def emit(self, event: AlertEvent) -> bool:
        headers = {"Content-Type": "application/json", **ntfy_headers(event)}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            with httpx.Client(timeout=self._timeout) as client:
                response = client.post(
                    self._url, json=self.payload(event), headers=headers
                )
        except Exception as exc:
            logger.warning(
                "reconciliation.alert.webhook_failed code=%s reason=%s",
                event.code,
                type(exc).__name__,
            )
            return False
        if not 200 <= response.status_code < 300:
            logger.warning(
                "reconciliation.alert.webhook_status code=%s status=%d",
                event.code,
                response.status_code,
            )
            return False
        return True


class CompositeAlertSink:
    """Fan out to several sinks; one failing sink never silences the others."""

    def __init__(self, sinks: Iterable[AlertSink]) -> None:
        self._sinks = tuple(sinks)

    def emit(self, event: AlertEvent) -> None:
        for sink in self._sinks:
            try:
                sink.emit(event)
            except Exception as exc:  # pragma: no cover - defensive
                logger.error(
                    "reconciliation.alert.sink_failed reason=%s", type(exc).__name__
                )


def _logging_sink() -> LoggingAlertSink:
    return _cached_logging_sink()


@lru_cache(maxsize=1)
def _cached_logging_sink() -> LoggingAlertSink:
    return LoggingAlertSink()


@lru_cache(maxsize=8)
def _cached_webhook_sink(url: str, token: str, timeout: float) -> WebhookAlertSink:
    return WebhookAlertSink(url, token=token, timeout=timeout)


def webhook_destination_state() -> dict[str, Any]:
    """Describe webhook configuration without revealing the URL or the token."""
    url = (os.getenv(WEBHOOK_URL_VARIABLE) or "").strip()
    token = (os.getenv(WEBHOOK_TOKEN_VARIABLE) or "").strip()
    if not url:
        return {
            "configured": False,
            "variable": WEBHOOK_URL_VARIABLE,
            "token_configured": bool(token),
        }
    try:
        parsed = _validated_webhook_url(url)
    except ValueError as exc:
        return {
            "configured": True,
            "valid": False,
            "reason": str(exc),
            "token_configured": bool(token),
        }
    host = (urlparse(parsed).hostname or "").lower()
    return {
        "configured": True,
        "valid": True,
        "scheme": urlparse(parsed).scheme,
        "loopback": host in _LOOPBACK_HOSTS,
        "token_configured": bool(token),
    }


def default_sink() -> AlertSink:
    """Resolve the process sink from the environment.

    ``SOFRA_ALERT_WEBHOOK_URL`` enables real delivery while the structured log
    line and Prometheus gauges are always kept. An invalid URL degrades to the
    local sink with one error line: monitoring must never take down a request.
    """
    url = (os.getenv(WEBHOOK_URL_VARIABLE) or "").strip()
    if not url:
        return _logging_sink()
    token = (os.getenv(WEBHOOK_TOKEN_VARIABLE) or "").strip()
    raw_timeout = (os.getenv(WEBHOOK_TIMEOUT_VARIABLE) or "").strip()
    try:
        timeout = (
            float(raw_timeout) if raw_timeout else DEFAULT_WEBHOOK_TIMEOUT_SECONDS
        )
    except ValueError:
        timeout = DEFAULT_WEBHOOK_TIMEOUT_SECONDS
    try:
        webhook = _cached_webhook_sink(url, token, timeout)
    except ValueError as exc:
        logger.error(
            "reconciliation.alert.webhook_config_invalid reason=%s", type(exc).__name__
        )
        return _logging_sink()
    return CompositeAlertSink((_logging_sink(), webhook))


# Low-cardinality gauges/counters; labels are the fixed alert codes above.
ALERTS_ACTIVE = Gauge(
    "sofra_reconciliation_alerts_active",
    "1 when a reconciliation alert is active, 0 when resolved.",
    ["code", "severity"],
)
ALERTS_TOTAL = Counter(
    "sofra_reconciliation_alerts_total",
    "Reconciliation alert events by code and state.",
    ["code", "state"],
)
SCHEDULER_LAST_RUN_SUCCESS = Gauge(
    "sofra_reconciliation_scheduler_last_run_success",
    "1 when the last reconciliation run completed, 0 when it failed.",
)
SCHEDULER_CONSECUTIVE_FAILURES = Gauge(
    "sofra_reconciliation_scheduler_consecutive_failures",
    "Consecutive failed reconciliation runs.",
)
STUCK_REFUNDS = Gauge(
    "sofra_reconciliation_refunds_stuck_processing",
    "Refunds in processing past the operational threshold.",
)


class LoggingAlertSink:
    """Default sink: one structured log line plus Prometheus state."""

    def emit(self, event: AlertEvent) -> None:
        alert = event.alert
        ALERTS_TOTAL.labels(code=alert.code, state=event.state).inc()
        if event.state == "resolved":
            ALERTS_ACTIVE.labels(code=alert.code, severity=alert.severity).set(0)
            logger.warning(
                "reconciliation.alert state=resolved code=%s severity=%s",
                alert.code,
                alert.severity,
            )
            return
        ALERTS_ACTIVE.labels(code=alert.code, severity=alert.severity).set(1)
        logger.warning(
            "reconciliation.alert state=%s code=%s severity=%s summary=%s detail=%s",
            event.state,
            alert.code,
            alert.severity,
            alert.summary,
            _safe_detail_text(alert.detail),
        )


# The only free-text detail values allowed in a log line are exception class
# names, so a provider message or a customer string can never leak through.
_SAFE_TEXT_KEYS = {"reason"}
_SAFE_TEXT = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]{0,60}$")


def _safe_detail_text(detail: dict[str, Any]) -> str:
    """Render only scalar, non-sensitive detail values into the log line."""
    parts = []
    for key in sorted(detail):
        value = detail[key]
        if isinstance(value, bool):
            parts.append(f"{key}={str(value).lower()}")
        elif isinstance(value, (int, float)):
            parts.append(f"{key}={value}")
        elif isinstance(value, str) and key in _SAFE_TEXT_KEYS:
            parts.append(f"{key}={value if _SAFE_TEXT.match(value) else 'redacted'}")
        elif value is None:
            continue
        else:
            parts.append(f"{key}=set")
    return ",".join(parts) or "none"


def count_stuck_refunds(
    session: Session,
    *,
    older_than_minutes: int = DEFAULT_STUCK_REFUND_MINUTES,
    now: datetime | None = None,
) -> int:
    """Count PayTabs refunds stuck in ``processing`` beyond the threshold.

    Read-only and bounded. Age is computed in Python so the check behaves the
    same on SQLite and PostgreSQL.
    """
    moment = _aware(now) or _utcnow()
    cutoff = moment - timedelta(minutes=max(1, int(older_than_minutes)))
    rows = session.scalars(
        select(FinanceRefund)
        .where(FinanceRefund.status == "processing")
        .limit(_STUCK_SCAN_LIMIT)
    )
    stuck = 0
    for row in rows:
        changed = _aware(row.updated_at) or _aware(row.created_at)
        if changed is not None and changed < cutoff:
            stuck += 1
    return stuck


def collect_alerts(
    *,
    status: dict[str, Any],
    now: datetime | None = None,
    stuck_refunds: int = 0,
    stuck_threshold: int = 5,
    failure_threshold: int = DEFAULT_ESCALATION_THRESHOLD,
    stale_workers: int | None = None,
    not_converged_workers: int | None = None,
) -> list[Alert]:
    """Build the active alert set from a scheduler status payload."""
    moment = _aware(now) or _utcnow()
    del moment  # only the codes matter here; recency is the dispatcher's job
    alerts: list[Alert] = []
    backoff = status.get("backoff") or {}
    diagnostics = status.get("diagnostics") or {}
    last = status.get("last_report") or {}
    compliance = status.get("compliance") or {}
    failures = int(backoff.get("consecutive_failures") or 0)
    severity, summary = CODES["scheduler_control_unavailable"]
    if not status.get("control_available", False):
        alerts.append(
            Alert(
                "scheduler_control_unavailable",
                severity,
                summary,
                {"enabled": bool(status.get("enabled"))},
            )
        )
    if status.get("enabled") and not status.get("running"):
        severity, summary = CODES["scheduler_not_running"]
        alerts.append(Alert("scheduler_not_running", severity, summary, {}))
    if status.get("paused") is True:
        severity, summary = CODES["scheduler_paused"]
        alerts.append(
            Alert(
                "scheduler_paused",
                severity,
                summary,
                {"version": (status.get("control") or {}).get("version")},
            )
        )
    if last.get("status") == "failed":
        severity, summary = CODES["scheduler_run_failed"]
        alerts.append(
            Alert(
                "scheduler_run_failed",
                severity,
                summary,
                {
                    "reason": last.get("failure_reason"),
                    "batches": int(last.get("batches") or 0),
                },
            )
        )
    if last.get("failure_reason") == "PaymentProviderNotConfigured":
        severity, summary = CODES["provider_not_configured"]
        alerts.append(
            Alert("provider_not_configured", severity, summary, {"failures": failures})
        )
    if failures >= failure_threshold:
        severity, summary = CODES["provider_errors_repeated"]
        alerts.append(
            Alert(
                "provider_errors_repeated",
                severity,
                summary,
                {"failures": failures, "threshold": failure_threshold},
            )
        )
    elif failures > 0:
        severity, summary = CODES["provider_backoff_active"]
        alerts.append(
            Alert("provider_backoff_active", severity, summary, {"failures": failures})
        )
    if stuck_refunds > 0:
        severity, summary = CODES["refunds_stuck_processing"]
        alerts.append(
            Alert(
                "refunds_stuck_processing",
                CRITICAL if stuck_refunds >= stuck_threshold else severity,
                summary,
                {"count": stuck_refunds},
            )
        )
    for code, label in (
        ("lock_release_failures", "advisory_lock_release_failed"),
        ("heartbeat_failures", "scheduler_heartbeat_failed"),
        ("control_read_failures", "scheduler_control_read_failed"),
    ):
        count = int(diagnostics.get(code) or 0)
        if count:
            severity, summary = CODES[label]
            alerts.append(Alert(label, severity, summary, {"count": count}))
    stale = (
        stale_workers
        if stale_workers is not None
        else int(compliance.get("stale") or 0)
    )
    if stale:
        severity, summary = CODES["scheduler_worker_stale"]
        alerts.append(
            Alert("scheduler_worker_stale", severity, summary, {"count": stale})
        )
    unconverged = (
        not_converged_workers
        if not_converged_workers is not None
        else int(compliance.get("not_converged") or 0)
    )
    if unconverged:
        severity, summary = CODES["scheduler_worker_not_converged"]
        alerts.append(
            Alert(
                "scheduler_worker_not_converged",
                severity,
                summary,
                {"count": unconverged},
            )
        )
    return alerts


@dataclass
class _Active:
    alert: Alert
    since: datetime
    last_emitted: datetime
    emit_count: int = 1


class AlertDispatcher:
    """Deduplicating dispatcher: raise once, remind rarely, recover once.

    The dispatcher is per process and deliberately simple: it holds the last
    known alert state so a monitoring integration is not flooded, and so a
    recovery notification is only sent when something was actually raised.
    """

    def __init__(
        self,
        sink: AlertSink | None = None,
        *,
        reminder_seconds: int = DEFAULT_REMINDER_SECONDS,
    ) -> None:
        self.sink: AlertSink = sink if sink is not None else default_sink()
        self.reminder_seconds = max(60, int(reminder_seconds))
        self._active: dict[str, _Active] = {}
        self.events: list[AlertEvent] = []

    def _emit(self, event: AlertEvent) -> None:
        self.events.append(event)
        try:
            self.sink.emit(event)
        except Exception as exc:  # pragma: no cover - a sink must never break us
            logger.error(
                "reconciliation.alert.sink_failed reason=%s", type(exc).__name__
            )

    def evaluate(
        self, alerts: Iterable[Alert], *, now: datetime | None = None
    ) -> list[AlertEvent]:
        moment = _aware(now) or _utcnow()
        current = {alert.code: alert for alert in alerts}
        raised: list[AlertEvent] = []
        for code, alert in current.items():
            existing = self._active.get(code)
            if existing is None:
                self._active[code] = _Active(
                    alert=alert, since=moment, last_emitted=moment
                )
                event = AlertEvent("raised", alert, moment)
                self._emit(event)
                raised.append(event)
                continue
            existing.alert = alert
            if (moment - existing.last_emitted) >= timedelta(
                seconds=self.reminder_seconds
            ):
                existing.last_emitted = moment
                existing.emit_count += 1
                event = AlertEvent("reminder", alert, moment)
                self._emit(event)
                raised.append(event)
        for code in list(self._active):
            if code in current:
                continue
            previous = self._active.pop(code)
            alert = Alert(
                previous.alert.code,
                previous.alert.severity,
                previous.alert.summary,
                {
                    "since": previous.since.isoformat(),
                    "emitted": previous.emit_count,
                },
            )
            event = AlertEvent("resolved", alert, moment)
            self._emit(event)
            raised.append(event)
        return raised

    def active_codes(self) -> list[str]:
        return sorted(self._active)

    def reset(self) -> None:
        self._active.clear()
        self.events.clear()


_DISPATCHER = AlertDispatcher()


def _update_scheduler_gauges(status: dict[str, Any]) -> None:
    last = status.get("last_report") or {}
    if last.get("status") == "completed":
        SCHEDULER_LAST_RUN_SUCCESS.set(1)
    elif last.get("status") == "failed":
        SCHEDULER_LAST_RUN_SUCCESS.set(0)
    SCHEDULER_CONSECUTIVE_FAILURES.set(
        int((status.get("backoff") or {}).get("consecutive_failures") or 0)
    )


def health(
    status: dict[str, Any],
    *,
    session: Session | None = None,
    now: datetime | None = None,
    stuck_after_minutes: int = DEFAULT_STUCK_REFUND_MINUTES,
    failure_threshold: int = DEFAULT_ESCALATION_THRESHOLD,
    dispatcher: AlertDispatcher | None = None,
) -> dict[str, Any]:
    """Evaluate alerts and return an operator-facing health payload.

    ``session`` is optional so a health check can still report process state when
    the database is the thing that is broken; a stuck-refund count is then simply
    omitted (and the control-unavailable alert fires).
    """
    moment = _aware(now) or _utcnow()
    stuck = 0
    if session is not None:
        stuck = count_stuck_refunds(
            session, older_than_minutes=stuck_after_minutes, now=moment
        )
    alerts = collect_alerts(
        status=status,
        now=moment,
        stuck_refunds=stuck,
        failure_threshold=failure_threshold,
    )
    active = dispatcher or _DISPATCHER
    events = active.evaluate(alerts, now=moment)
    _update_scheduler_gauges(status)
    STUCK_REFUNDS.set(stuck)
    highest = max(
        (SEVERITY_ORDER[alert.severity] for alert in alerts), default=-1
    )
    if highest >= SEVERITY_ORDER[CRITICAL]:
        overall = "critical"
    elif highest >= SEVERITY_ORDER[WARNING]:
        overall = "degraded"
    else:
        overall = "ok"
    return {
        "status": overall,
        "generated_at": moment.isoformat(),
        "alerts": [alert.as_dict() for alert in alerts],
        "events": [event.as_dict() for event in events],
        "stuck_refunds": stuck,
        "stuck_threshold_minutes": stuck_after_minutes,
    }


def control_snapshot(session: Session) -> dict[str, Any]:
    """Control state for the health payload without raising on failure."""
    try:
        return scheduler_control.get_control(session).as_dict()
    except Exception:
        return {"available": False}


def reset_dispatcher() -> None:
    """Tests only: forget dedupe state between cases."""
    _DISPATCHER.reset()


__all__ = [
    "ALERTS_ACTIVE",
    "Alert",
    "AlertDispatcher",
    "AlertEvent",
    "AlertSink",
    "CODES",
    "CompositeAlertSink",
    "WEBHOOK_URL_VARIABLE",
    "CRITICAL",
    "DEFAULT_ESCALATION_THRESHOLD",
    "DEFAULT_STUCK_REFUND_MINUTES",
    "INFO",
    "LoggingAlertSink",
    "SEVERITY_ORDER",
    "WARNING",
    "collect_alerts",
    "control_snapshot",
    "count_stuck_refunds",
    "WebhookAlertSink",
    "default_sink",
    "health",
    "reset_dispatcher",
    "webhook_destination_state",
]
