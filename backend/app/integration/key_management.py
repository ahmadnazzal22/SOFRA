"""Secret-hiding adapters over the Phase 1 key ring.

Phase 1 already implements HMAC, ``kid`` resolution, rotation overlap and
verification. This module only adds a repr-safe construction path and an
explicit rotation step that returns a new ring instead of mutating live state.
No secret store is contacted and no key material is logged.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.integration import security

KID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


@dataclass(frozen=True)
class KeyDescriptor:
    """A secret-bearing descriptor whose repr never reveals the secret."""

    kid: str
    secret: bytes = field(repr=False)
    valid_from: int
    valid_until: int | None = None

    def __post_init__(self) -> None:
        if KID_RE.fullmatch(self.kid) is None:
            raise ValueError("kid has an unsupported format")
        if not self.secret:
            raise ValueError("secret must not be empty")
        if self.valid_until is not None and self.valid_until < self.valid_from:
            raise ValueError("valid_until must not precede valid_from")


class ManagedKeyRing:
    """A repr-safe wrapper around the Phase 1 ``KeyRing``."""

    def __init__(self, descriptors: Iterable[KeyDescriptor], active_kid: str) -> None:
        collected = tuple(descriptors)
        kids = tuple(item.kid for item in collected)
        if len(set(kids)) != len(kids):
            raise ValueError("duplicate kid in key descriptors")
        if active_kid not in kids:
            raise ValueError("active_kid is not registered")
        self._active_kid = active_kid
        self._kids = kids
        self._keyring = security.KeyRing(
            [
                security.SigningKey(
                    kid=item.kid,
                    secret=item.secret,
                    valid_from=item.valid_from,
                    valid_until=item.valid_until,
                )
                for item in collected
            ],
            active_kid=active_kid,
        )

    def __repr__(self) -> str:
        return (
            f"ManagedKeyRing(active_kid={self._active_kid!r}, "
            f"kids={self._kids!r}, secret=redacted)"
        )

    @property
    def active_kid(self) -> str:
        return self._active_kid

    @property
    def kids(self) -> tuple[str, ...]:
        return self._kids

    def verifier(
        self,
        *,
        tolerance_seconds: int = security.TOLERANCE_SECONDS,
        replay_ttl_seconds: int = security.REPLAY_TTL_SECONDS,
    ) -> security.Verifier:
        return security.Verifier(
            self._keyring,
            tolerance_seconds=tolerance_seconds,
            replay_ttl_seconds=replay_ttl_seconds,
        )

    def signer(self) -> security.Signer:
        return security.Signer(self._keyring)

    def rotate(
        self, descriptors: Iterable[KeyDescriptor], active_kid: str
    ) -> ManagedKeyRing:
        """Return a replacement ring; the old one remains usable for overlap."""
        return ManagedKeyRing(descriptors, active_kid)
