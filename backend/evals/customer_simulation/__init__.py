"""Reactive Jordanian-Arabic customer simulation for the SOFRA assistant.

The package uses ``langwatch/scenario`` as the turn-taking and scenario
orchestrator.  The customer is a deterministic, persona-driven agent adapter
(``customer.py``) and the assistant under test is the real
``run_assistant_turn`` runtime (``bridge.py``).  A deterministic tool-calling
stand-in for the model layer is used because no local model runtime is
available on this machine; see ``docs/assistant_customer_simulation.md``.
"""

from .models import (
    Goal,
    Move,
    Persona,
    Scenario,
    ToolEvent,
    TurnObservation,
)
from .personas import PERSONAS
from .scenarios import SCENARIOS

__all__ = [
    "Goal",
    "Move",
    "Persona",
    "Scenario",
    "ToolEvent",
    "TurnObservation",
    "PERSONAS",
    "SCENARIOS",
]
