"""Framework-agnostic Phase 2 webhook receiver.

This is a callable boundary, not a FastAPI route and not an application startup
hook. A caller supplies the request body, headers, a database session and a
Phase 1 verifier. All verification, deduplication, ordering and recording is
delegated to the closed Phase 1 inbox; this module only adds explicit HTTP-like
validation, status mapping and redacted observability.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.integration import contract, inbox, observability, security
from app.integration.observability import Phase2Observer
from app.integration.runtime_config import Phase2Config, Phase2Disabled

CONTENT_TYPE_HEADER = "content-type"
JSON_CONTENT_TYPE = "application/json"


@dataclass(frozen=True)
class ReceiverResult:
    status: str
    http_status: int
    reason: str | None = None
    row_id: UUID | None = None
    event_id: str | None = None


Handler = Callable[[contract.IntegrationEnvelope], dict[str, object]]


def _signature_field(header: str, name: str) -> str | None:
    for part in header.split(","):
        key, separator, value = part.strip().partition("=")
        if separator and key == name:
            return value
    return None


def _safe_reason(value: str | None, fallback: str) -> str:
    if not value:
        return fallback
    token = observability.safe_token(value.split(":", 1)[0])
    return token if token and token != "redacted" else fallback


class WebhookReceiver:
    """Receive one signed envelope without any network or provider access."""

    def __init__(
        self,
        *,
        config: Phase2Config,
        verifier: security.Verifier,
        observer: Phase2Observer | None = None,
        handler: Handler | None = None,
    ) -> None:
        self._config = config
        self._verifier = verifier
        self._observer = observer or Phase2Observer()
        self._handler: Handler = handler or contract.record_only_handler

    @property
    def observer(self) -> Phase2Observer:
        return self._observer

    def handle(
        self,
        session: Session,
        *,
        body: bytes,
        headers: Mapping[str, str],
        now: datetime | None = None,
    ) -> ReceiverResult:
        """Validate and record one request. The caller owns the commit."""
        try:
            self._config.require_receiver()
        except Phase2Disabled:
            return self._finish(
                ReceiverResult("disabled", 503, "phase2_disabled"), event_id=None
            )

        if len(body) > self._config.max_body_bytes:
            return self._finish(
                ReceiverResult("body_too_large", 413, "body_too_large"),
                event_id=None,
            )
        envelope = self._parse_for_validation(body)

        content_type = security.get_header(headers, CONTENT_TYPE_HEADER)
        media_type = (content_type or "").split(";", 1)[0].strip().lower()
        if media_type != JSON_CONTENT_TYPE:
            return self._finish(
                ReceiverResult("unsupported_content_type", 415, "json_required"),
                event_id=envelope.event_id if envelope else None,
            )

        event_id_header = security.get_header(headers, security.EVENT_ID_HEADER)
        if not event_id_header:
            return self._finish(
                ReceiverResult("missing_event_id_header", 400, "event_id_required"),
                event_id=envelope.event_id if envelope else None,
            )
        if envelope is not None and event_id_header != envelope.event_id:
            return self._finish(
                ReceiverResult("event_id_header_mismatch", 400, "event_id_mismatch"),
                event_id=envelope.event_id,
            )

        signature_header = security.get_header(headers, security.SIGNATURE_HEADER)
        timestamp_header = security.get_header(headers, security.TIMESTAMP_HEADER)
        if (
            signature_header
            and timestamp_header
            and _signature_field(signature_header, "t") != timestamp_header
        ):
            return self._finish(
                ReceiverResult(
                    "timestamp_header_mismatch", 400, "timestamp_mismatch"
                ),
                event_id=envelope.event_id if envelope else None,
            )

        try:
            result = inbox.receive(
                session,
                owner=self._config.owner,
                raw_body=body,
                headers=headers,
                verifier=self._verifier,
                handler=self._handler,
                now=now,
            )
        except security.ReplayedMessage:
            return self._finish(
                ReceiverResult("replay", 409, "replay_detected"),
                event_id=envelope.event_id if envelope else None,
            )
        except security.UnknownKey:
            return self._finish(
                ReceiverResult("unknown_kid", 401, "unknown_kid"),
                event_id=envelope.event_id if envelope else None,
            )
        except security.ExpiredTimestamp:
            return self._finish(
                ReceiverResult("expired_timestamp", 401, "timestamp_outside_window"),
                event_id=envelope.event_id if envelope else None,
            )
        except (security.MalformedSignature, security.InvalidSignature):
            return self._finish(
                ReceiverResult("invalid_signature", 401, "signature_invalid"),
                event_id=envelope.event_id if envelope else None,
            )
        except security.SignatureError:
            return self._finish(
                ReceiverResult("signature_error", 401, "signature_error"),
                event_id=envelope.event_id if envelope else None,
            )
        except inbox.InboxError:
            return self._finish(
                ReceiverResult("stored_integrity_failure", 409, "stored_bytes_changed"),
                event_id=envelope.event_id if envelope else None,
            )

        status = "duplicate" if result.duplicate else result.status
        reason = _safe_reason(result.reason, status)
        response = ReceiverResult(
            status=status,
            http_status=_http_status(status),
            reason=None if status == "applied" else reason,
            row_id=result.row_id,
            event_id=envelope.event_id if envelope else None,
        )
        return self._finish(response, event_id=response.event_id)

    def _parse_for_validation(self, body: bytes) -> contract.IntegrationEnvelope | None:
        try:
            return contract.parse_envelope(body)
        except ValueError:
            return None

    def _finish(
        self, result: ReceiverResult, *, event_id: str | None
    ) -> ReceiverResult:
        self._observer.increment("receiver.requests")
        self._observer.increment(f"receiver.{result.status}")
        self._observer.record(
            "receiver",
            result.status,
            event_id=event_id,
            detail=result.reason,
        )
        return result


def _http_status(status: str) -> int:
    if status in ("applied", "duplicate", "ignored"):
        return 200
    if status in ("deferred", "received", "processing"):
        return 202
    if status in ("conflict", "stored_integrity_failure", "replay"):
        return 409
    if status == "disabled":
        return 503
    return 422
