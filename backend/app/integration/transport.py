"""Isolated in-memory transport for Phase 1 tests.

No socket, no provider and no external message is ever used. A policy hook
lets tests simulate disconnects and transient failures deterministically.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from app.integration.outbox import DeliveryResult, Transport


@dataclass(frozen=True)
class DeliveredMessage:
    source: str
    target: str
    event_id: str
    body: str
    headers: dict[str, str]


@dataclass
class Mailbox:
    """Thread-safe, per-target mailbox shared by two in-process repositories."""

    _messages: dict[str, list[DeliveredMessage]] = field(
        default_factory=lambda: defaultdict(list)
    )
    _policy: Callable[[str, DeliveredMessage, int], DeliveryResult | None] | None = None
    _attempts: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def set_policy(
        self,
        policy: Callable[[str, DeliveredMessage, int], DeliveryResult | None] | None,
    ) -> None:
        with self._lock:
            self._policy = policy
            self._attempts.clear()

    def publish(self, message: DeliveredMessage) -> DeliveryResult:
        with self._lock:
            self._attempts[message.event_id] += 1
            attempt = self._attempts[message.event_id]
            policy = self._policy
        if policy is not None:
            outcome = policy(message.target, message, attempt)
            if outcome is not None:
                return outcome
        with self._lock:
            self._messages[message.target].append(message)
        return DeliveryResult(ok=True, detail="delivered")

    def drain(self, target: str) -> list[DeliveredMessage]:
        with self._lock:
            messages = list(self._messages.get(target, ()))
            self._messages[target] = []
        return messages

    def peek(self, target: str) -> list[DeliveredMessage]:
        with self._lock:
            return list(self._messages.get(target, ()))

    def count(self, target: str) -> int:
        with self._lock:
            return len(self._messages.get(target, ()))


class InMemoryTransport(Transport):
    """A Transport implementation backed by a Mailbox (tests only)."""

    def __init__(self, mailbox: Mailbox, source: str) -> None:
        self._mailbox = mailbox
        self._source = source

    def send(
        self,
        *,
        target: str,
        event_id: str,
        body: str,
        headers: Mapping[str, str],
    ) -> DeliveryResult:
        message = DeliveredMessage(
            source=self._source,
            target=target,
            event_id=event_id,
            body=body,
            headers=dict(headers),
        )
        return self._mailbox.publish(message)
