"""Run the SOFRA assistant against reactive Jordanian customer journeys.

``langwatch/scenario`` owns turn-taking, the transcript, and early termination.
The assistant adapter calls the real ``run_assistant_turn`` path through
``bridge.AssistantBridge``; the customer adapter is the deterministic persona
policy in ``customer.py``.  No model provider is required.

The module imports ``scenario`` lazily so the rest of the evaluation package can
be imported and unit-tested in the normal backend virtual environment, where the
simulation dependency is intentionally not installed.
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy.engine import Engine

from .bridge import (
    AssistantBridge,
    SimulationContext,
    history_from_messages,
)
from .catalog_vocabulary import CatalogVocabulary
from .customer import CustomerPolicy
from .models import Scenario, ScenarioRun
from .personas import PERSONAS


def _make_adapters(
    bridge: AssistantBridge,
    context: SimulationContext,
    policy: CustomerPolicy,
) -> tuple[Any, Any]:
    import scenario

    class SofraAssistantAgent(scenario.AgentAdapter):
        """The real SOFRA runtime, exposed as the scenario's agent under test."""

        name = "SOFRA Assistant"

        async def call(self, input: Any) -> Any:
            user_message = input.last_new_user_message_str()
            history = history_from_messages(list(input.messages))
            observation = bridge.answer(user_message, history)
            return {"role": "assistant", "content": observation.answer}

    class JordanianCustomerAgent(scenario.AgentAdapter):
        """A reactive persona, not a fixed script."""

        name = "Jordanian Customer"
        role = scenario.AgentRole.USER

        async def call(self, input: Any) -> Any:
            del input
            observation = context.observations[-1] if context.observations else None
            message = policy.next_message(observation)
            return message or "خلص، شكراً."

    return SofraAssistantAgent(), JordanianCustomerAgent()


def _build_script(
    scenario_module: Any,
    scenario_definition: Scenario,
    context: SimulationContext,
    policy: CustomerPolicy,
) -> list[Any]:
    def check_step(last: bool) -> Any:
        def step(state: Any) -> Any:
            observation = context.observations[-1] if context.observations else None
            if last:
                return scenario_module.succeed("max turns reached")(state)
            if observation is not None and policy.peek(observation) is None:
                return scenario_module.succeed(
                    "customer has no further moves"
                )(state)
            return None

        return step

    script: list[Any] = [scenario_module.user(scenario_definition.opening)]
    for turn in range(scenario_definition.max_turns):
        script.append(scenario_module.agent())
        script.append(check_step(last=turn == scenario_definition.max_turns - 1))
        if turn < scenario_definition.max_turns - 1:
            script.append(scenario_module.user())
    return script


async def run_scenario_async(
    engine: Engine,
    scenario_definition: Scenario,
    vocabulary: CatalogVocabulary | None = None,
) -> ScenarioRun:
    """Run one journey on the caller's event loop."""

    import scenario

    context = SimulationContext(
        scenario=scenario_definition,
        vocabulary=vocabulary or CatalogVocabulary((), (), ()),
    )
    bridge = AssistantBridge(engine, context)
    policy = CustomerPolicy(
        scenario=scenario_definition,
        persona=PERSONAS[scenario_definition.persona_key],
    )
    assistant, customer = _make_adapters(bridge, context, policy)
    script = _build_script(scenario, scenario_definition, context, policy)

    result = None
    error: str | None = None
    try:
        result = await scenario.run(
            name=f"customer-simulation/{scenario_definition.key}",
            description=scenario_definition.goal_description,
            agents=[assistant, customer],
            script=script,
            max_turns=max(scenario_definition.max_turns * 2 + 2, 4),
        )
    except Exception as exc:  # pragma: no cover - defensive
        error = f"{type(exc).__name__}: {exc}"
    finally:
        context.finish()
    return ScenarioRun(
        scenario=scenario_definition,
        observations=context.observations,
        skipped_moves=list(policy.skipped_moves),
        script_success=bool(result.success) if result is not None else False,
        script_reasoning=result.reasoning if result is not None else None,
        script_error=error,
        elapsed_ms=context.elapsed_ms,
        query_count=context.query_count,
    )


def run_scenario(
    engine: Engine,
    scenario_definition: Scenario,
    vocabulary: CatalogVocabulary | None = None,
) -> ScenarioRun:
    """Synchronous wrapper used by the CLI and by integration tests."""

    return asyncio.run(
        run_scenario_async(engine, scenario_definition, vocabulary)
    )
