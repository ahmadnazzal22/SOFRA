"""Default-disabled Phase 2 runtime configuration.

This module never reads environment variables, settings files or secrets.
Activation is an explicit in-process choice made by a caller, and even then
the receiver and worker each require their own flag.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.integration.contract import LOCAL_SOURCE
from app.integration.financial_gates import FinancialGate


class Phase2Disabled(RuntimeError):
    """Raised when a Phase 2 component is called while disabled."""


@dataclass(frozen=True)
class Phase2Config:
    """Explicit, inert-by-default configuration for receiver and worker."""

    owner: str = LOCAL_SOURCE
    enabled: bool = False
    receiver_enabled: bool = False
    worker_enabled: bool = False
    max_body_bytes: int = 1_048_576
    financial_gate: FinancialGate = field(default_factory=FinancialGate)

    def __post_init__(self) -> None:
        if not self.owner or len(self.owner) > 16:
            raise ValueError("owner must be 1-16 characters")
        if self.max_body_bytes < 1:
            raise ValueError("max_body_bytes must be positive")

    @property
    def receiver_active(self) -> bool:
        return self.enabled and self.receiver_enabled

    @property
    def worker_active(self) -> bool:
        return self.enabled and self.worker_enabled

    def require_receiver(self) -> None:
        if not self.receiver_active:
            raise Phase2Disabled("phase2 receiver is disabled")

    def require_worker(self) -> None:
        if not self.worker_active:
            raise Phase2Disabled("phase2 worker is disabled")
