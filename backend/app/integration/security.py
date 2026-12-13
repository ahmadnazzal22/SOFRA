"""HMAC-SHA256 signed envelopes with key id, rotation and replay protection.

Self-contained (stdlib only) so the cross-repository tests can load it under
an alias. Secrets are never logged and never persisted by this module.
"""

from __future__ import annotations

import hashlib
import hmac
import threading
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

SIGNATURE_HEADER = "x-sofra-signature"
TIMESTAMP_HEADER = "x-sofra-timestamp"
EVENT_ID_HEADER = "x-sofra-event-id"
TOLERANCE_SECONDS = 300
REPLAY_TTL_SECONDS = 600


class SignatureError(ValueError):
    """Base class for every fail-closed signature verification failure."""


class MalformedSignature(SignatureError):
    """The signature header could not be parsed."""


class ExpiredTimestamp(SignatureError):
    """The signed timestamp is outside the accepted window."""


class UnknownKey(SignatureError):
    """The referenced kid is unknown, not yet valid or revoked."""


class InvalidSignature(SignatureError):
    """The HMAC does not match."""


class ReplayedMessage(SignatureError):
    """The exact signed bytes were already accepted recently."""


@dataclass(frozen=True)
class SigningKey:
    kid: str
    secret: bytes
    valid_from: int
    valid_until: int | None = None

    def is_valid_at(self, moment: int) -> bool:
        if moment < self.valid_from:
            return False
        return self.valid_until is None or moment <= self.valid_until


class KeyRing:
    """A small in-memory key registry supporting overlap during rotation."""

    def __init__(self, keys: Iterable[SigningKey], active_kid: str) -> None:
        self._keys: dict[str, SigningKey] = {}
        for key in keys:
            if key.kid in self._keys:
                raise ValueError(f"duplicate kid: {key.kid}")
            self._keys[key.kid] = key
        if active_kid not in self._keys:
            raise ValueError("active_kid is not registered")
        self._active_kid = active_kid

    @property
    def active_kid(self) -> str:
        return self._active_kid

    def set_active(self, kid: str) -> None:
        if kid not in self._keys:
            raise UnknownKey("unknown active kid")
        self._active_kid = kid

    def add(self, key: SigningKey) -> None:
        if key.kid in self._keys:
            raise ValueError(f"duplicate kid: {key.kid}")
        self._keys[key.kid] = key

    def revoke(self, kid: str) -> None:
        if kid == self._active_kid:
            raise ValueError("cannot revoke the active kid")
        self._keys.pop(kid, None)

    def resolve(self, kid: str, moment: int) -> SigningKey:
        key = self._keys.get(kid)
        if key is None or not key.is_valid_at(moment):
            raise UnknownKey("unknown or inactive key id")
        return key


def signed_bytes(timestamp: int, kid: str, body: bytes) -> bytes:
    """Canonical signed material: ascii timestamp + '.' + kid + '.' + body."""
    return (
        str(timestamp).encode("ascii")
        + b"."
        + kid.encode("ascii")
        + b"."
        + body
    )


def signature_header(timestamp: int, kid: str, signature: str) -> str:
    return f"t={timestamp},kid={kid},v1={signature}"


def get_header(headers: Mapping[str, str], name: str) -> str | None:
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return None


class Signer:
    def __init__(self, keyring: KeyRing) -> None:
        self._keyring = keyring

    def sign(
        self, body: bytes, *, now: int | None = None
    ) -> tuple[int, str, str]:
        moment = int(time.time()) if now is None else int(now)
        key = self._keyring.resolve(self._keyring.active_kid, moment)
        digest = hmac.new(
            key.secret, signed_bytes(moment, key.kid, body), hashlib.sha256
        ).hexdigest()
        return moment, key.kid, digest


class Verifier:
    """Verifies signatures and rejects exact replays in a bounded window."""

    def __init__(
        self,
        keyring: KeyRing,
        *,
        tolerance_seconds: int = TOLERANCE_SECONDS,
        replay_ttl_seconds: int = REPLAY_TTL_SECONDS,
    ) -> None:
        if tolerance_seconds < 0 or replay_ttl_seconds < 0:
            raise ValueError("window lengths must be non-negative")
        self._keyring = keyring
        self._tolerance = tolerance_seconds
        self._replay_ttl = replay_ttl_seconds
        self._seen: dict[str, int] = {}
        self._lock = threading.Lock()

    def verify(
        self,
        body: bytes,
        headers: Mapping[str, str],
        *,
        now: int | None = None,
    ) -> str:
        moment = int(time.time()) if now is None else int(now)
        header = get_header(headers, SIGNATURE_HEADER)
        if not header:
            raise MalformedSignature("missing signature header")
        timestamps: list[str] = []
        kids: list[str] = []
        signatures: list[str] = []
        for part in header.split(","):
            name, separator, value = part.strip().partition("=")
            if not separator or not value:
                raise MalformedSignature("malformed signature header")
            if name == "t":
                timestamps.append(value)
            elif name == "kid":
                kids.append(value)
            elif name == "v1":
                signatures.append(value)
            else:
                raise MalformedSignature("unknown signature header field")
        if len(timestamps) != 1 or len(kids) != 1 or not signatures:
            raise MalformedSignature("signature header is incomplete")
        try:
            sent = int(timestamps[0])
        except ValueError as exc:
            raise MalformedSignature("invalid timestamp") from exc
        if abs(moment - sent) > self._tolerance:
            raise ExpiredTimestamp("timestamp outside the accepted window")
        kid = kids[0]
        key = self._keyring.resolve(kid, moment)
        expected = hmac.new(
            key.secret, signed_bytes(sent, kid, body), hashlib.sha256
        ).hexdigest()
        if not any(hmac.compare_digest(expected, value) for value in signatures):
            raise InvalidSignature("invalid signature")
        fingerprint = hashlib.sha256(signed_bytes(sent, kid, body)).hexdigest()
        with self._lock:
            cutoff = moment - self._replay_ttl
            stale = [item for item, expiry in self._seen.items() if expiry < cutoff]
            for item in stale:
                self._seen.pop(item, None)
            if fingerprint in self._seen:
                raise ReplayedMessage("message replay detected")
            self._seen[fingerprint] = moment + self._replay_ttl
        return kid

    def verify_stored(self, body: bytes, header: str) -> str:
        """Verify durably stored signed bytes without freshness/replay windows.

        A retry replays a row that was already accepted once, so timestamp
        tolerance and replay suppression belong to the original receive. This
        check proves the persisted bytes still match the persisted signature
        and that the stored key was valid when the event was signed.
        """
        if not header:
            raise MalformedSignature("missing stored signature header")
        timestamps: list[str] = []
        kids: list[str] = []
        signatures: list[str] = []
        for part in header.split(","):
            name, separator, value = part.strip().partition("=")
            if not separator or not value:
                raise MalformedSignature("malformed stored signature header")
            if name == "t":
                timestamps.append(value)
            elif name == "kid":
                kids.append(value)
            elif name == "v1":
                signatures.append(value)
            else:
                raise MalformedSignature("unknown stored signature header field")
        if len(timestamps) != 1 or len(kids) != 1 or not signatures:
            raise MalformedSignature("stored signature header is incomplete")
        try:
            sent = int(timestamps[0])
        except ValueError as exc:
            raise MalformedSignature("invalid stored timestamp") from exc
        kid = kids[0]
        key = self._keyring.resolve(kid, sent)
        expected = hmac.new(
            key.secret, signed_bytes(sent, kid, body), hashlib.sha256
        ).hexdigest()
        if not any(hmac.compare_digest(expected, value) for value in signatures):
            raise InvalidSignature("stored signature does not match stored body")
        return kid
