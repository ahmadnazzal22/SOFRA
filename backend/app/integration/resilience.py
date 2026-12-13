"""Transport failure containment for the explicitly invoked Phase 2 worker.

Phase 1 defines the ``Transport`` protocol but leaves exception handling to
the caller. This wrapper converts timeouts and disconnects into retryable
delivery results so a failed call cannot leave an outbox row locked until the
stale-lock timeout. No socket or provider call is made here.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from app.integration.outbox import DeliveryResult, Transport

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.integration.observability import Phase2Observer


class GuardedTransport:
    """Convert transport exceptions into bounded, non-secret statuses."""

    def __init__(
        self, delegate: Transport, *, observer: Phase2Observer | None = None
    ) -> None:
        self._delegate = delegate
        self._observer = observer

    def send(
        self,
        *,
        target: str,
        event_id: str,
        body: str,
        headers: Mapping[str, str],
    ) -> DeliveryResult:
        try:
            result = self._delegate.send(
                target=target, event_id=event_id, body=body, headers=headers
            )
        except TimeoutError:
            return self._failure("timeout", retryable=True, event_id=event_id)
        except ConnectionError:
            return self._failure("disconnect", retryable=True, event_id=event_id)
        except Exception:  # noqa: BLE001 - contain unknown transport failures
            return self._failure("transport_error", retryable=False, event_id=event_id)
        if not isinstance(result, DeliveryResult):
            return self._failure(
                "invalid_transport_result", retryable=False, event_id=event_id
            )
        if not result.ok and self._observer is not None:
            self._observer.increment("transport.failed")
            self._observer.record(
                "transport",
                "delivery_failed",
                event_id=event_id,
                detail=safe_detail(result.error),
            )
        return result

    def _failure(
        self, detail: str, *, retryable: bool, event_id: str
    ) -> DeliveryResult:
        if self._observer is not None:
            self._observer.increment(f"transport.{detail}")
            self._observer.record(
                "transport",
                "exception_contained",
                event_id=event_id,
                detail=detail,
            )
        return DeliveryResult(
            ok=False,
            error=detail,
            retryable=retryable,
            detail=detail,
        )


def safe_detail(error: str | None) -> str:
    """Map an arbitrary transport error to an allowlisted metric token."""
    if not error:
        return "transport_failed"
    lowered = error.strip().lower()
    for token in ("timeout", "disconnect", "connection", "reset", "refused"):
        if token in lowered:
            return token
    return "transport_failed"
