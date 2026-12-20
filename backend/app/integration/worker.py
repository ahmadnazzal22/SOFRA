"""Explicitly invoked Phase 2 worker for the Phase 1 outbox and inbox.

There is no loop, background task, startup hook or scheduler here. A caller
creates the worker, calls ``process_once`` with a session and commits (or rolls
back) the transaction. All durable state transitions remain in Phase 1.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy.orm import Session

from app.integration import contract, inbox, observability, outbox, security
from app.integration.observability import (
    HealthReport,
    Phase2Observer,
    health_report,
    readiness_report,
)
from app.integration.resilience import GuardedTransport
from app.integration.runtime_config import Phase2Config

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.integration.outbox import Transport


class IntegrationWorker:
    """One explicit cycle over outbox dispatch and inbox retries."""

    def __init__(
        self,
        *,
        config: Phase2Config,
        transport: Transport,
        verifier: security.Verifier,
        observer: Phase2Observer | None = None,
        handler: inbox.Handler | None = None,
        worker_id: str = "phase2-local-worker",
        batch_limit: int = 50,
    ) -> None:
        if batch_limit < 1:
            raise ValueError("batch_limit must be positive")
        if not worker_id or len(worker_id) > 64:
            raise ValueError("worker_id must be 1-64 characters")
        self._config = config
        self._transport = transport
        self._verifier = verifier
        self._observer = observer or Phase2Observer()
        self._handler = handler or contract.record_only_handler
        self._worker_id = worker_id
        self._batch_limit = batch_limit

    @property
    def observer(self) -> Phase2Observer:
        return self._observer

    def health(self) -> HealthReport:
        return health_report(self._config)

    def readiness(self) -> HealthReport:
        return readiness_report(
            self._config,
            keyring_available=self._verifier is not None,
            transport_available=self._transport is not None,
        )

    def process_once(
        self, session: Session, *, now: datetime | None = None
    ) -> dict[str, int]:
        """Run one bounded cycle. The caller owns commit and rollback."""
        self._config.require_worker()
        guarded = GuardedTransport(self._transport, observer=self._observer)
        dispatched = outbox.dispatch_batch(
            session,
            transport=guarded,
            owner=self._config.owner,
            worker_id=self._worker_id,
            limit=self._batch_limit,
            now=now,
        )
        failed = inbox.retry_failed(
            session,
            owner=self._config.owner,
            handler=self._handler,
            verifier=self._verifier,
            limit=self._batch_limit,
            now=now,
        )
        deferred = inbox.retry_deferred(
            session,
            owner=self._config.owner,
            handler=self._handler,
            verifier=self._verifier,
            limit=self._batch_limit,
            now=now,
        )
        merged: dict[str, int] = {}
        for prefix, counts in (
            ("outbox", dispatched),
            ("inbox_failed", failed),
            ("inbox_deferred", deferred),
        ):
            for key, value in counts.items():
                merged[f"{prefix}.{key}"] = int(value)
        self._observer.increment("worker.cycles")
        for key, value in merged.items():
            self._observer.increment(f"worker.{key}", amount=value)
        self._observer.record("worker", "cycle_completed", detail="ok")
        return merged

    def metrics(
        self, session: Session, *, owner: str | None = None
    ) -> dict[str, int]:
        """Merge Phase 1 status counts with Phase 2 observer counters."""
        owner = owner or self._config.owner
        result: dict[str, int] = {}
        for prefix, counts in (
            ("outbox", outbox.metrics(session, owner=owner)),
            ("inbox", inbox.metrics(session, owner=owner)),
            ("phase2", self._observer.snapshot()),
        ):
            for key, value in counts.items():
                result[f"{prefix}.{key}"] = int(value)
        return result


def build_headers(
    *, timestamp: int, kid: str, signature: str, event_id: str
) -> Mapping[str, str]:
    """Build the exact header set expected by the Phase 2 receiver."""
    return {
        "content-type": "application/json",
        security.SIGNATURE_HEADER: security.signature_header(
            timestamp, kid, signature
        ),
        security.TIMESTAMP_HEADER: str(timestamp),
        security.EVENT_ID_HEADER: event_id,
    }


def sanitized_metric_names(metrics: dict[str, int]) -> tuple[str, ...]:
    """Expose only allowlisted metric names to a monitoring surface."""
    return tuple(
        key for key in metrics if observability.safe_token(key) == key
    )
