"""Redacted Phase 2 counters, records and health/readiness reports.

Only allowlisted tokens are stored. Bodies, headers, signatures and secret
bytes are never passed into this module's records or rendered log lines.
"""

from __future__ import annotations

import re
import threading
from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.integration.runtime_config import Phase2Config

SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:/,-]{1,160}$")


def safe_token(value: str | None) -> str | None:
    """Return a short allowlisted token, or ``redacted`` for anything else."""
    if value is None:
        return None
    if SAFE_TOKEN_RE.fullmatch(value) is None:
        return "redacted"
    return value


@dataclass(frozen=True)
class LogRecord:
    component: str
    event: str
    event_id: str | None = None
    kid: str | None = None
    detail: str | None = None


@dataclass(frozen=True)
class HealthReport:
    status: str
    reasons: tuple[str, ...]


class Phase2Observer:
    """Thread-safe in-process metrics and sanitized log records."""

    def __init__(self) -> None:
        self._counters: dict[str, int] = defaultdict(int)
        self._records: list[LogRecord] = []
        self._lock = threading.Lock()

    def increment(self, metric: str, *, amount: int = 1) -> None:
        token = safe_token(metric)
        if token is None or token == "redacted":
            raise ValueError("metric name is not an allowlisted token")
        with self._lock:
            self._counters[token] += amount

    def record(
        self,
        component: str,
        event: str,
        *,
        event_id: str | None = None,
        kid: str | None = None,
        detail: str | None = None,
    ) -> None:
        record = LogRecord(
            component=safe_token(component) or "component",
            event=safe_token(event) or "event",
            event_id=safe_token(event_id),
            kid=safe_token(kid),
            detail=safe_token(detail),
        )
        with self._lock:
            self._records.append(record)

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(sorted(self._counters.items()))

    def records(self) -> tuple[LogRecord, ...]:
        with self._lock:
            return tuple(self._records)

    def render_logs(self) -> tuple[str, ...]:
        rendered: list[str] = []
        for item in self.records():
            parts = [
                f"component={item.component}",
                f"event={item.event}",
                f"event_id={item.event_id or '-'}",
                f"kid={item.kid or '-'}",
                f"detail={item.detail or '-'}",
            ]
            rendered.append(" ".join(parts))
        return tuple(rendered)


def health_report(config: Phase2Config) -> HealthReport:
    """Report explicit disabled/ok state; no key material is inspected."""
    if not config.enabled:
        return HealthReport("disabled", ("phase2_disabled",))
    return HealthReport("ok", ())


def readiness_report(
    config: Phase2Config,
    *,
    keyring_available: bool,
    transport_available: bool,
) -> HealthReport:
    """Report readiness using only explicit boolean inputs."""
    reasons: list[str] = []
    if not config.enabled:
        reasons.append("phase2_disabled")
    if not config.receiver_enabled:
        reasons.append("receiver_disabled")
    if not config.worker_enabled:
        reasons.append("worker_disabled")
    if not keyring_available:
        reasons.append("keyring_unavailable")
    if not transport_available:
        reasons.append("transport_unavailable")
    status = "ready" if not reasons else "not_ready"
    return HealthReport(status, tuple(reasons))
