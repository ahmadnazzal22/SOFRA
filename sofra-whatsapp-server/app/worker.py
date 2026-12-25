from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
import time
from typing import Any

from app.config import Settings
from app.meta_client import MetaApiError, MetaClient
from app.services.message_service import render_template_body
from app.storage import (
    fetch_due_messages,
    insert_dead_letter,
    list_templates,
    pending_message_ids,
    update_message,
)

logger = logging.getLogger(__name__)


class Worker:
    def __init__(self, settings: Settings, meta_client: Any | None = None):
        self.settings = settings
        if meta_client is None:
            if settings.provider_name == "waha":
                from app.waha_client import WahaClient

                meta_client = WahaClient(settings)
            else:
                meta_client = MetaClient(settings)
        self.meta_client = meta_client
        self.provider_client = meta_client
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        # Real-send freshness policy.
        #
        # Primary discriminator: the ids already waiting in the outbox when this
        # worker was constructed. Ids are exact and immune to timezone, precision and
        # clock changes, so "queued while mock was on" can never leak out later.
        # Secondary: a wall-clock comparison (epoch seconds, timezone-free) that also
        # catches pending rows inserted by another process with an old timestamp.
        self._started_at = time.time()
        self._backlog_ids: set[str] = self._snapshot_backlog_ids()
        self._guard_warned: set[str] = set()

    def _snapshot_backlog_ids(self) -> set[str]:
        try:
            return pending_message_ids(self.settings.db_path)
        except sqlite3.Error:  # pragma: no cover - fresh/uninitialised database
            logger.warning("could not snapshot outbox backlog; relying on wall clock")
            return set()

    def start(self) -> None:
        if not self.settings.worker_enabled:
            return
        self._thread = threading.Thread(target=self._run, name="wa-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)

    def _run(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._main())
        finally:
            self._loop.close()

    async def _main(self) -> None:
        while not self._stop.is_set():
            try:
                await self._process_batch()
            except Exception:  # pragma: no cover - defensive
                logger.exception("worker batch failed")
            await asyncio.sleep(self.settings.worker_poll_seconds)

    def real_send_blocked_reason(self, message: dict[str, Any]) -> str | None:
        """Returns a reason when a REAL send must not happen, else None.

        Mock mode is always allowed (it performs no network call). For real sends two
        explicit switches plus a freshness check are required, so disabling mock cannot
        silently deliver a backlog that was queued while the service was in mock mode.
        """
        if self.settings.mock_meta:
            return None
        if not self.settings.real_send_enabled:
            return "real_send_disabled"
        if message["id"] in self._backlog_ids:
            return "stale_backlog_message"
        if time.time() < self._started_at:
            # The wall clock is behind this process's start, so stored timestamps can
            # no longer prove freshness. Fail closed instead of risking a stale send.
            return "wall_clock_moved_backwards"
        if message["created_at"] < self._started_at:
            return "stale_pending_message"
        return None

    def _warn_guard(self, reason: str, msg_id: str) -> None:
        key = f"{reason}:{msg_id}"
        if key in self._guard_warned:
            return
        self._guard_warned.add(key)
        logger.warning(
            "real send blocked (%s) for message %s; leaving it untouched in the outbox",
            reason,
            msg_id,
        )

    async def _process_batch(self) -> None:
        # While real sending is armed, held backlog rows are excluded at query level so
        # they cannot occupy the batch window and stall genuinely new messages.
        guard_active = (not self.settings.mock_meta) and self.settings.real_send_enabled
        due = fetch_due_messages(
            self.settings.db_path,
            limit=20,
            exclude_ids=self._backlog_ids if guard_active else None,
        )
        for message in due:
            reason = self.real_send_blocked_reason(message)
            if reason is not None:
                self._warn_guard(reason, message["id"])
                continue
            await self._process_one(message)

    async def _process_one(self, message: dict[str, Any]) -> None:
        msg_id = message["id"]
        from app.storage import claim_message

        if not claim_message(self.settings.db_path, msg_id):
            return
        # claimed; continue processing
        try:
            if message["kind"] == "text":
                body = message["payload"].get("body", "")
                result = await self.meta_client.send_text(message["recipient"], body)
            else:
                template_name = message["template_name"] or message["payload"].get("template_name")
                language = message["payload"].get("language", "ar")
                variables = message["payload"].get("variables", {})
                components = message["payload"].get("components")
                # If a local template exists, render body for logging only (Meta uses approved template).
                templates = { (t["name"], t["language"]): t for t in list_templates(self.settings.db_path) }
                local = templates.get((template_name, language))
                if local is not None:
                    render_template_body(local["body"], variables)
                result = await self.meta_client.send_template(
                    message["recipient"],
                    template_name,
                    language=language,
                    components=components,
                    variables=variables,
                )
            update_message(
                self.settings.db_path,
                msg_id,
                status="sent",
                attempts=message["attempts"] + 1,
                meta_message_id=result.meta_message_id,
                error_code=None,
                error_message=None,
                updated_at=time.time(),
            )
        except MetaApiError as exc:
            attempts = message["attempts"] + 1
            if (not exc.retryable) or attempts >= message["max_attempts"]:
                update_message(
                    self.settings.db_path,
                    msg_id,
                    status="failed",
                    attempts=attempts,
                    error_code=str(exc.status_code),
                    error_message=exc.message[:500],
                    updated_at=time.time(),
                )
                insert_dead_letter(self.settings.db_path, msg_id, "non_retryable_or_max_attempts", message)
                update_message(self.settings.db_path, msg_id, status="dead_letter", updated_at=time.time())
            else:
                delay = self._backoff(attempts, exc.retry_after)
                update_message(
                    self.settings.db_path,
                    msg_id,
                    status="failed",
                    attempts=attempts,
                    next_attempt_at=time.time() + delay,
                    error_code=str(exc.status_code),
                    error_message=exc.message[:500],
                    updated_at=time.time(),
                )
        except Exception as exc:  # noqa: BLE001
            attempts = message["attempts"] + 1
            if attempts >= message["max_attempts"]:
                # Unexpected errors must also respect the retry ceiling, otherwise a
                # deterministic bug retries forever instead of surfacing as dead letter.
                update_message(
                    self.settings.db_path,
                    msg_id,
                    status="failed",
                    attempts=attempts,
                    error_code="exception",
                    error_message=str(exc)[:500],
                    updated_at=time.time(),
                )
                insert_dead_letter(self.settings.db_path, msg_id, "unexpected_exception_max_attempts", message)
                update_message(self.settings.db_path, msg_id, status="dead_letter", updated_at=time.time())
                return
            delay = self._backoff(attempts, None)
            update_message(
                self.settings.db_path,
                msg_id,
                status="failed",
                attempts=attempts,
                next_attempt_at=time.time() + delay,
                error_code="exception",
                error_message=str(exc)[:500],
                updated_at=time.time(),
            )

    def _backoff(self, attempts: int, retry_after: float | None) -> float:
        if retry_after is not None and retry_after > 0:
            return min(retry_after, 300.0)
        # Exponential backoff with cap.
        return min(2 ** min(attempts, 8), 300.0)