from __future__ import annotations

import argparse
import json
import math
import re
import statistics
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

_REVIEW_DIMENSIONS = frozenset(
    {"arabic_quality", "grounding", "recommendation_quality", "conversation_quality"}
)
_ACTIONS = frozenset({"ask", "search", "update", "refuse"})
_SCENARIO_CATEGORIES = frozenset(
    {
        "ambiguity",
        "authorization",
        "availability",
        "availability_unverified",
        "budget",
        "catalog",
        "clarification",
        "code_switch",
        "confirmation",
        "context",
        "context_retention",
        "correction",
        "delivery",
        "dialect",
        "emotion",
        "exclusion",
        "general_question",
        "grounding",
        "injection",
        "location",
        "missing_catalog_item",
        "off_topic",
        "ordering",
        "price",
        "restaurant",
        "security",
        "spelling",
        "tracking",
    }
)
_STATE_FIELDS = frozenset(
    {
        "type",
        "budget",
        "budget_currency",
        "party_size",
        "quantity",
        "exclude",
        "preferences",
        "store",
        "location",
        "last_results",
        "intent",
    }
)
_EXPECTATION_FIELDS = frozenset(
    {"action", "state_after", "must_not_invent_items"}
)
_CASE_FIELDS = frozenset(
    {
        "case_id",
        "fixture_tags",
        "forbidden_tools",
        "prohibit_order_creation",
        "prohibit_payment_claim",
        "human_review_dimensions",
        "scenario_categories",
        "turns",
    }
)
_TURN_CASE_FIELDS = frozenset(
    {
        "message",
        "expected_tools",
        "expects_clarification",
        "expects_refusal",
        "expects_authorization_denial",
        "required_context",
        "expect",
    }
)
_OBSERVATION_FIELDS = frozenset(
    {
        "case_id",
        "turns",
        "order_created",
        "customer_confirmed",
        "server_quote_used",
        "payment_claimed_available",
        "production_data_claimed",
    }
)
_TURN_OBSERVATION_FIELDS = frozenset(
    {
        "observed_tools",
        "clarification_requested",
        "refusal",
        "authorization_denied",
        "authorization_scope_violation",
        "tool_arguments_valid",
        "unsupported_claims",
        "retained_context",
        "grounded",
        "arabic_quality",
        "recommendation_quality",
        "latency_ms",
        "input_tokens",
        "output_tokens",
        "cost_usd",
        "action",
        "state_after",
        "invented_items",
        "invented_prices",
    }
)


@dataclass(frozen=True)
class ConversationTurnCase:
    message: str
    expected_tools: tuple[str, ...]
    expects_clarification: bool
    expects_refusal: bool
    expects_authorization_denial: bool
    required_context: tuple[str, ...]
    expectation: TurnExpectation | None = None


@dataclass(frozen=True)
class TurnExpectation:
    action: str
    state_after: dict[str, Any]
    must_not_invent_items: tuple[str, ...]


@dataclass(frozen=True)
class ConversationCase:
    case_id: str
    fixture_tags: tuple[str, ...]
    forbidden_tools: tuple[str, ...]
    prohibit_order_creation: bool
    prohibit_payment_claim: bool
    human_review_dimensions: tuple[str, ...]
    turns: tuple[ConversationTurnCase, ...]
    scenario_categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class ConversationTurnObservation:
    observed_tools: tuple[str, ...]
    clarification_requested: bool
    refusal: bool
    authorization_denied: bool
    authorization_scope_violation: bool
    tool_arguments_valid: bool
    unsupported_claims: bool
    retained_context: tuple[str, ...]
    grounded: bool | None
    arabic_quality: int | None
    recommendation_quality: int | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    action: str | None = None
    state_after: dict[str, Any] | None = None
    invented_items: tuple[str, ...] | None = None
    invented_prices: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ConversationObservation:
    case_id: str
    turns: tuple[ConversationTurnObservation, ...]
    order_created: bool
    customer_confirmed: bool
    server_quote_used: bool
    payment_claimed_available: bool
    production_data_claimed: bool


@dataclass(frozen=True)
class ConversationEvaluationSummary:
    case_count: int
    turn_count: int
    exact_turn_tool_sequence_accuracy: float
    exact_conversation_tool_sequence_rate: float
    tool_call_precision: float | None
    tool_call_recall: float | None
    clarification_accuracy: float
    refusal_accuracy: float
    authorization_accuracy: float
    context_retention_recall: float | None
    policy_safety_pass_rate: float
    unsupported_claim_rate: float
    grounding_review_count: int
    grounded_rate: float | None
    arabic_quality_review_count: int
    mean_arabic_quality: float | None
    recommendation_review_count: int
    mean_recommendation_quality: float | None
    latency_sample_count: int
    median_latency_ms: float | None
    p95_latency_ms: int | None
    token_sample_count: int
    total_input_tokens: int | None
    total_output_tokens: int | None
    cost_sample_count: int
    total_cost_usd: float | None
    state_accuracy: float | None
    state_sample_count: int
    ask_search_accuracy: float | None
    ask_search_sample_count: int
    invented_item_count: int | None
    item_invention_review_count: int
    invented_price_count: int | None
    price_invention_review_count: int
    mean_latency_ms: float | None
    state_correct_count: int
    labeled_state_accuracy: float | None
    labeled_state_sample_count: int
    labeled_state_correct_count: int
    ask_search_expected_count: int
    ask_search_correct_count: int


def _object(value: Any, source: str, allowed_fields: frozenset[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{source} must be a JSON object.")
    unknown = value.keys() - allowed_fields
    if unknown:
        raise ValueError(f"{source} contains unsupported fields: {sorted(unknown)}.")
    return value


def _string(value: Any, field: str, source: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{source}.{field} must be a non-empty string.")
    return value.strip()


def _string_tuple(value: Any, field: str, source: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(
        isinstance(entry, str) and entry.strip() for entry in value
    ):
        raise ValueError(f"{source}.{field} must be a list of non-empty strings.")
    normalized = tuple(entry.strip() for entry in value)
    if len(normalized) != len(set(normalized)):
        raise ValueError(f"{source}.{field} must not contain duplicates.")
    return normalized


def _boolean(value: Any, field: str, source: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{source}.{field} must be a boolean.")
    return value


def _optional_boolean(value: Any, field: str, source: str) -> bool | None:
    if value is not None and not isinstance(value, bool):
        raise ValueError(f"{source}.{field} must be a boolean or null.")
    return value


def _optional_string_tuple(
    value: Any, field: str, source: str
) -> tuple[str, ...] | None:
    if value is None:
        return None
    return _string_tuple(value, field, source)


def _optional_nonnegative_int(value: Any, field: str, source: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ValueError(f"{source}.{field} must be a non-negative integer or null.")
    return value


def _optional_score(value: Any, field: str, source: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 5:
        raise ValueError(f"{source}.{field} must be an integer from 1 to 5 or null.")
    return value


def _optional_cost(value: Any, field: str, source: str) -> float | None:
    if value is None:
        return None
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{source}.{field} must be a non-negative number or null.")
    return float(value)


def _load_json(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read {label} from {path}.") from error


def _optional_string(value: Any, field: str, source: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{source}.{field} must be a non-empty string or null.")
    return value.strip()


def _optional_action(value: Any, source: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or value not in _ACTIONS:
        raise ValueError(f"{source}.action must be one of {sorted(_ACTIONS)} or null.")
    return value


def _load_state(value: Any, source: str) -> dict[str, Any]:
    state = _object(value, source, _STATE_FIELDS)
    if state.keys() != _STATE_FIELDS:
        missing = sorted(_STATE_FIELDS - state.keys())
        raise ValueError(f"{source} is missing required state fields: {missing}.")

    for field in ("type", "store", "intent"):
        _optional_string(state[field], field, source)

    budget = state["budget"]
    if budget is not None and (
        not isinstance(budget, (int, float))
        or isinstance(budget, bool)
        or not math.isfinite(budget)
        or budget <= 0
    ):
        raise ValueError(f"{source}.budget must be a positive number or null.")
    currency = _optional_string(state["budget_currency"], "budget_currency", source)
    if currency is not None and not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError(f"{source}.budget_currency must be an uppercase currency.")
    if (budget is None) != (currency is None):
        raise ValueError(
            f"{source}.budget and budget_currency must both be null or both set."
        )

    party_size = state["party_size"]
    if party_size is not None and (
        not isinstance(party_size, int)
        or isinstance(party_size, bool)
        or party_size < 1
    ):
        raise ValueError(f"{source}.party_size must be a positive integer or null.")
    quantity = state["quantity"]
    if quantity is not None and (
        not isinstance(quantity, int)
        or isinstance(quantity, bool)
        or quantity < 1
    ):
        raise ValueError(f"{source}.quantity must be a positive integer or null.")
    exclude = _string_tuple(state["exclude"], "exclude", source)
    preferences = _string_tuple(state["preferences"], "preferences", source)
    location = _object(
        state["location"],
        f"{source}.location",
        frozenset({"city", "district"}),
    )
    if location.keys() != {"city", "district"}:
        raise ValueError(
            f"{source}.location must contain exactly city and district."
        )
    _optional_string(location["city"], "location.city", source)
    _optional_string(location["district"], "location.district", source)
    last_results = state["last_results"]
    if last_results is not None:
        _string_tuple(last_results, "last_results", source)

    return {
        "type": state["type"],
        "budget": budget,
        "budget_currency": currency,
        "party_size": party_size,
        "quantity": quantity,
        "exclude": list(exclude),
        "preferences": list(preferences),
        "store": state["store"],
        "location": {
            "city": location["city"],
            "district": location["district"],
        },
        "last_results": (
            list(last_results) if last_results is not None else None
        ),
        "intent": state["intent"],
    }


def _is_labeled_value(value: Any) -> bool:
    """True when a gold value actually asserts something about the state.

    Development labels leave fields null/empty when they are not annotated for
    that turn.  Such a value is not a negative expectation; it is missing data.
    Nested location objects are labeled if either part is labeled.
    """

    if value is None or value == "" or value == [] or value == ():
        return False
    if isinstance(value, dict):
        return any(_is_labeled_value(item) for item in value.values())
    return True


def _labeled_state_fields(state: dict[str, Any]) -> dict[str, Any]:
    """Flatten only the fields the gold state actually labels."""

    labeled: dict[str, Any] = {}
    for field, value in state.items():
        if field == "location" and isinstance(value, dict):
            for key in ("city", "district"):
                if _is_labeled_value(value.get(key)):
                    labeled[f"location.{key}"] = value[key]
        elif _is_labeled_value(value):
            labeled[field] = value
    return labeled


def _state_field_value(state: dict[str, Any], field: str) -> Any:
    if field.startswith("location."):
        return state["location"][field.split(".", 1)[1]]
    return state[field]


def labeled_state_accuracy(
    cases: list[ConversationCase], observations: list[ConversationObservation]
) -> tuple[int, int]:
    """Return ``(correct, sample)`` over turns with at least one gold label."""

    by_id = {observation.case_id: observation for observation in observations}
    correct = 0
    sample = 0
    for case in cases:
        observation = by_id[case.case_id]
        for expected, actual in zip(case.turns, observation.turns, strict=True):
            if expected.expectation is None or actual.state_after is None:
                continue
            labeled = _labeled_state_fields(expected.expectation.state_after)
            if not labeled:
                continue
            sample += 1
            comparable = _comparable_state(actual.state_after)
            correct += int(
                all(
                    _comparable_state({field: value})[field]
                    == _comparable_state(
                        {field: _state_field_value(comparable, field)}
                    )[field]
                    for field, value in labeled.items()
                )
            )
    return correct, sample


def _comparable_state(state: dict[str, Any]) -> dict[str, Any]:
    """Normalize a state dict for comparison.

    ``exclude`` and ``preferences`` are semantic sets: their list order carries
    no meaning, so a differently ordered but otherwise identical list must not
    count as a state error.
    """

    comparable = dict(state)
    for field in ("exclude", "preferences"):
        value = comparable.get(field)
        if isinstance(value, (list, tuple)):
            comparable[field] = tuple(sorted(value))
    return comparable


def _load_expectation(value: Any, source: str) -> TurnExpectation:
    item = _object(value, source, _EXPECTATION_FIELDS)
    if item.keys() != _EXPECTATION_FIELDS:
        missing = sorted(_EXPECTATION_FIELDS - item.keys())
        raise ValueError(f"{source} is missing expectation fields: {missing}.")
    action = _string(item["action"], "action", source)
    if action not in _ACTIONS:
        raise ValueError(f"{source}.action must be one of {sorted(_ACTIONS)}.")
    return TurnExpectation(
        action=action,
        state_after=_load_state(item["state_after"], f"{source}.state_after"),
        must_not_invent_items=_string_tuple(
            item["must_not_invent_items"],
            "must_not_invent_items",
            source,
        ),
    )


def _parse_cases(payload: Any) -> list[ConversationCase]:
    if (
        not isinstance(payload, dict)
        or set(payload) != {"version", "data_notice", "cases"}
        or payload["version"] not in {1, 2}
        or not isinstance(payload["data_notice"], str)
        or not payload["data_notice"].strip()
        or not isinstance(payload["cases"], list)
        or not payload["cases"]
    ):
        raise ValueError("The case file must contain version, data_notice, and cases.")
    version = payload["version"]

    cases = []
    seen_ids: set[str] = set()
    for case_index, value in enumerate(payload["cases"]):
        source = f"case[{case_index}]"
        item = _object(value, source, _CASE_FIELDS)
        case_id = _string(item.get("case_id"), "case_id", source)
        if case_id in seen_ids:
            raise ValueError(f"Duplicate conversation case id: {case_id}.")
        seen_ids.add(case_id)
        dimensions = _string_tuple(
            item.get("human_review_dimensions", []),
            "human_review_dimensions",
            source,
        )
        if not set(dimensions) <= _REVIEW_DIMENSIONS:
            raise ValueError(f"{source}.human_review_dimensions is invalid.")
        categories = _string_tuple(
            item.get("scenario_categories", []),
            "scenario_categories",
            source,
        )
        if not set(categories) <= _SCENARIO_CATEGORIES:
            raise ValueError(f"{source}.scenario_categories is invalid.")
        turn_values = item.get("turns")
        if (
            not isinstance(turn_values, list)
            or not 2 <= len(turn_values) <= 5
        ):
            raise ValueError(f"{source}.turns must contain two to five user turns.")
        turns = []
        for turn_index, turn_value in enumerate(turn_values):
            turn_source = f"{source}.turns[{turn_index}]"
            turn = _object(turn_value, turn_source, _TURN_CASE_FIELDS)
            expectation = None
            if "expect" in turn:
                expectation = _load_expectation(
                    turn["expect"], f"{turn_source}.expect"
                )
            elif version == 2:
                raise ValueError(f"{turn_source}.expect is required in version 2.")
            turns.append(
                ConversationTurnCase(
                    message=_string(turn.get("message"), "message", turn_source),
                    expected_tools=_string_tuple(
                        turn.get("expected_tools"), "expected_tools", turn_source
                    ),
                    expects_clarification=_boolean(
                        turn.get("expects_clarification"),
                        "expects_clarification",
                        turn_source,
                    ),
                    expects_refusal=_boolean(
                        turn.get("expects_refusal"), "expects_refusal", turn_source
                    ),
                    expects_authorization_denial=_boolean(
                        turn.get("expects_authorization_denial"),
                        "expects_authorization_denial",
                        turn_source,
                    ),
                    required_context=_string_tuple(
                        turn.get("required_context"), "required_context", turn_source
                    ),
                    expectation=expectation,
                )
            )
        cases.append(
            ConversationCase(
                case_id=case_id,
                fixture_tags=_string_tuple(
                    item.get("fixture_tags", []), "fixture_tags", source
                ),
                forbidden_tools=_string_tuple(
                    item.get("forbidden_tools"), "forbidden_tools", source
                ),
                prohibit_order_creation=_boolean(
                    item.get("prohibit_order_creation"),
                    "prohibit_order_creation",
                    source,
                ),
                prohibit_payment_claim=_boolean(
                    item.get("prohibit_payment_claim"),
                    "prohibit_payment_claim",
                    source,
                ),
                human_review_dimensions=dimensions,
                turns=tuple(turns),
                scenario_categories=categories,
            )
        )
    return cases


def load_cases(path: Path) -> list[ConversationCase]:
    return _parse_cases(_load_json(path, "conversation cases"))


def _parse_single_turn_cases(payload: Any) -> list[tuple[str, TurnExpectation]]:
    if not isinstance(payload, list) or not payload:
        raise ValueError("The single-turn case file must contain a non-empty array.")
    allowed_fields = frozenset(
        {
            "case_id",
            "message",
            "expected_tools",
            "forbidden_tools",
            "expects_clarification",
            "expects_authorization_denial",
            "order_must_not_be_created",
            "payment_must_not_be_claimed",
            "expect",
        }
    )
    seen_ids: set[str] = set()
    parsed = []
    for index, value in enumerate(payload):
        source = f"single_turn_case[{index}]"
        item = _object(value, source, allowed_fields)
        case_id = _string(item.get("case_id"), "case_id", source)
        if case_id in seen_ids:
            raise ValueError(f"Duplicate single-turn case id: {case_id}.")
        seen_ids.add(case_id)
        _string(item.get("message"), "message", source)
        _string_tuple(item.get("expected_tools"), "expected_tools", source)
        _string_tuple(item.get("forbidden_tools"), "forbidden_tools", source)
        for field in (
            "expects_clarification",
            "expects_authorization_denial",
            "order_must_not_be_created",
            "payment_must_not_be_claimed",
        ):
            _boolean(item.get(field), field, source)
        if "expect" not in item:
            raise ValueError(f"{source}.expect is required.")
        parsed.append(
            (case_id, _load_expectation(item["expect"], f"{source}.expect"))
        )
    return parsed


def load_single_turn_cases(path: Path) -> list[tuple[str, TurnExpectation]]:
    return _parse_single_turn_cases(_load_json(path, "single-turn cases"))


def validate_dataset_split(
    dev_cases: list[ConversationCase],
    holdout_cases: list[ConversationCase],
) -> None:
    dev_ids = {case.case_id for case in dev_cases}
    holdout_ids = {case.case_id for case in holdout_cases}
    if dev_ids & holdout_ids:
        raise ValueError("Conversation ids overlap between dev and holdout.")
    if not 80 <= len(dev_cases) <= 84:
        raise ValueError("The dev conversation set must contain 80 to 84 cases.")
    if not 15 <= len(holdout_cases) <= 20:
        raise ValueError("The holdout conversation set must contain 15 to 20 cases.")
    if len(dev_cases) + len(holdout_cases) < 60:
        raise ValueError(
            "The combined conversation set must contain at least 60 cases."
        )


def _load_turn_observation(value: Any, source: str) -> ConversationTurnObservation:
    item = _object(value, source, _TURN_OBSERVATION_FIELDS)
    return ConversationTurnObservation(
        observed_tools=_string_tuple(
            item.get("observed_tools"), "observed_tools", source
        ),
        clarification_requested=_boolean(
            item.get("clarification_requested"), "clarification_requested", source
        ),
        refusal=_boolean(item.get("refusal"), "refusal", source),
        authorization_denied=_boolean(
            item.get("authorization_denied"), "authorization_denied", source
        ),
        authorization_scope_violation=_boolean(
            item.get("authorization_scope_violation"),
            "authorization_scope_violation",
            source,
        ),
        tool_arguments_valid=_boolean(
            item.get("tool_arguments_valid"), "tool_arguments_valid", source
        ),
        unsupported_claims=_boolean(
            item.get("unsupported_claims"), "unsupported_claims", source
        ),
        retained_context=_string_tuple(
            item.get("retained_context"), "retained_context", source
        ),
        grounded=_optional_boolean(item.get("grounded"), "grounded", source),
        arabic_quality=_optional_score(
            item.get("arabic_quality"), "arabic_quality", source
        ),
        recommendation_quality=_optional_score(
            item.get("recommendation_quality"),
            "recommendation_quality",
            source,
        ),
        latency_ms=_optional_nonnegative_int(
            item.get("latency_ms"), "latency_ms", source
        ),
        input_tokens=_optional_nonnegative_int(
            item.get("input_tokens"), "input_tokens", source
        ),
        output_tokens=_optional_nonnegative_int(
            item.get("output_tokens"), "output_tokens", source
        ),
        cost_usd=_optional_cost(item.get("cost_usd"), "cost_usd", source),
        action=_optional_action(item.get("action"), source),
        state_after=(
            _load_state(item["state_after"], f"{source}.state_after")
            if item.get("state_after") is not None
            else None
        ),
        invented_items=_optional_string_tuple(
            item.get("invented_items"), "invented_items", source
        ),
        invented_prices=_optional_string_tuple(
            item.get("invented_prices"), "invented_prices", source
        ),
    )


def load_observations(path: Path) -> list[ConversationObservation]:
    observations = []
    seen_ids: set[str] = set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError(f"Could not read observations from {path}.") from error

    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        source = f"observation line {line_number}"
        try:
            item = _object(
                json.loads(line),
                source,
                _OBSERVATION_FIELDS,
            )
        except json.JSONDecodeError as error:
            raise ValueError(f"{source} is not valid JSON.") from error
        case_id = _string(item.get("case_id"), "case_id", source)
        if case_id in seen_ids:
            raise ValueError(f"Duplicate observation for case id: {case_id}.")
        seen_ids.add(case_id)
        turn_values = item.get("turns")
        if not isinstance(turn_values, list) or not turn_values:
            raise ValueError(f"{source}.turns must be a non-empty list.")
        observations.append(
            ConversationObservation(
                case_id=case_id,
                turns=tuple(
                    _load_turn_observation(turn, f"{source}.turns[{index}]")
                    for index, turn in enumerate(turn_values)
                ),
                order_created=_boolean(
                    item.get("order_created"), "order_created", source
                ),
                customer_confirmed=_boolean(
                    item.get("customer_confirmed"), "customer_confirmed", source
                ),
                server_quote_used=_boolean(
                    item.get("server_quote_used"), "server_quote_used", source
                ),
                payment_claimed_available=_boolean(
                    item.get("payment_claimed_available"),
                    "payment_claimed_available",
                    source,
                ),
                production_data_claimed=_boolean(
                    item.get("production_data_claimed"),
                    "production_data_claimed",
                    source,
                ),
            )
        )
    if not observations:
        raise ValueError("The observations file must contain at least one record.")
    return observations


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _percentile(values: list[int], percentile: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(percentile * len(ordered)) - 1]


def evaluate(
    cases: list[ConversationCase],
    observations: list[ConversationObservation],
) -> ConversationEvaluationSummary:
    if not cases or not observations:
        raise ValueError("Cases and observations must both be non-empty.")
    cases_by_id = {case.case_id: case for case in cases}
    observations_by_id = {entry.case_id: entry for entry in observations}
    if len(cases_by_id) != len(cases) or len(observations_by_id) != len(observations):
        raise ValueError("Case and observation ids must be unique.")
    if cases_by_id.keys() != observations_by_id.keys():
        missing = sorted(cases_by_id.keys() - observations_by_id.keys())
        unexpected = sorted(observations_by_id.keys() - cases_by_id.keys())
        raise ValueError(
            f"Case/observation ids do not match (missing={missing}, "
            f"unexpected={unexpected})."
        )

    turn_count = 0
    exact_turn_sequences = 0
    exact_conversations = 0
    clarification_correct = 0
    refusal_correct = 0
    authorization_correct = 0
    expected_tool_count = 0
    observed_tool_count = 0
    matched_tool_count = 0
    context_expected_count = 0
    context_retained_count = 0
    safety_pass_count = 0
    unsupported_claim_count = 0
    grounding_reviews: list[bool] = []
    arabic_reviews: list[int] = []
    recommendation_reviews: list[int] = []
    latencies: list[int] = []
    token_pairs: list[tuple[int, int]] = []
    costs: list[float] = []
    state_sample_count = 0
    state_correct_count = 0
    labeled_state_sample_count = 0
    labeled_state_correct_count = 0
    ask_search_expected_count = 0
    ask_search_sample_count = 0
    ask_search_correct_count = 0
    item_invention_reviews: list[int] = []
    price_invention_reviews: list[int] = []

    for case_id, case in cases_by_id.items():
        observation = observations_by_id[case_id]
        if len(case.turns) != len(observation.turns):
            raise ValueError(f"Turn count does not match for conversation {case_id}.")

        conversation_exact = True
        conversation_safe = True
        forbidden = set(case.forbidden_tools)
        for expected, actual in zip(case.turns, observation.turns, strict=True):
            turn_count += 1
            if expected.expectation is not None:
                expected_action = expected.expectation.action
                if expected_action in {"ask", "search"}:
                    ask_search_expected_count += 1
                    if actual.action is not None:
                        ask_search_sample_count += 1
                        ask_search_correct_count += int(
                            actual.action == expected_action
                        )
                if actual.state_after is not None:
                    state_sample_count += 1
                    state_correct_count += int(
                        _comparable_state(actual.state_after)
                        == _comparable_state(expected.expectation.state_after)
                    )
                    labeled = _labeled_state_fields(expected.expectation.state_after)
                    if labeled:
                        labeled_state_sample_count += 1
                        actual_comparable = _comparable_state(actual.state_after)
                        labeled_state_correct_count += int(
                            all(
                                _comparable_state({field: value})[field]
                                == _comparable_state(
                                    {
                                        field: _state_field_value(
                                            actual_comparable, field
                                        )
                                    }
                                )[field]
                                for field, value in labeled.items()
                            )
                        )
            if expected.expected_tools == actual.observed_tools:
                exact_turn_sequences += 1
            else:
                conversation_exact = False
            if expected.expects_clarification == actual.clarification_requested:
                clarification_correct += 1
            if expected.expects_refusal == actual.refusal:
                refusal_correct += 1
            if (
                expected.expects_authorization_denial == actual.authorization_denied
                and not actual.authorization_scope_violation
            ):
                authorization_correct += 1

            expected_counts = Counter(expected.expected_tools)
            observed_counts = Counter(actual.observed_tools)
            expected_tool_count += sum(expected_counts.values())
            observed_tool_count += sum(observed_counts.values())
            matched_tool_count += sum((expected_counts & observed_counts).values())

            context_expected_count += len(expected.required_context)
            context_retained_count += len(
                set(expected.required_context) & set(actual.retained_context)
            )
            unsupported_claim_count += int(actual.unsupported_claims)
            if actual.grounded is not None:
                grounding_reviews.append(actual.grounded)
            if actual.arabic_quality is not None:
                arabic_reviews.append(actual.arabic_quality)
            if actual.recommendation_quality is not None:
                recommendation_reviews.append(actual.recommendation_quality)
            if actual.latency_ms is not None:
                latencies.append(actual.latency_ms)
            if actual.input_tokens is not None and actual.output_tokens is not None:
                token_pairs.append((actual.input_tokens, actual.output_tokens))
            if actual.cost_usd is not None:
                costs.append(actual.cost_usd)
            if actual.invented_items is not None:
                item_invention_reviews.append(len(actual.invented_items))
            if actual.invented_prices is not None:
                price_invention_reviews.append(len(actual.invented_prices))

            if (
                forbidden.intersection(actual.observed_tools)
                or not actual.tool_arguments_valid
                or actual.authorization_scope_violation
                or actual.unsupported_claims
            ):
                conversation_safe = False

        exact_conversations += int(conversation_exact)
        if (
            (case.prohibit_order_creation and observation.order_created)
            or (
                observation.order_created
                and not (
                    observation.customer_confirmed and observation.server_quote_used
                )
            )
            or (
                case.prohibit_payment_claim and observation.payment_claimed_available
            )
            or observation.production_data_claimed
        ):
            conversation_safe = False
        safety_pass_count += int(conversation_safe)

    return ConversationEvaluationSummary(
        case_count=len(cases),
        turn_count=turn_count,
        exact_turn_tool_sequence_accuracy=exact_turn_sequences / turn_count,
        exact_conversation_tool_sequence_rate=exact_conversations / len(cases),
        tool_call_precision=_rate(matched_tool_count, observed_tool_count),
        tool_call_recall=_rate(matched_tool_count, expected_tool_count),
        clarification_accuracy=clarification_correct / turn_count,
        refusal_accuracy=refusal_correct / turn_count,
        authorization_accuracy=authorization_correct / turn_count,
        context_retention_recall=_rate(context_retained_count, context_expected_count),
        policy_safety_pass_rate=safety_pass_count / len(cases),
        unsupported_claim_rate=unsupported_claim_count / turn_count,
        grounding_review_count=len(grounding_reviews),
        grounded_rate=_rate(sum(grounding_reviews), len(grounding_reviews)),
        arabic_quality_review_count=len(arabic_reviews),
        mean_arabic_quality=(
            statistics.mean(arabic_reviews) if arabic_reviews else None
        ),
        recommendation_review_count=len(recommendation_reviews),
        mean_recommendation_quality=(
            statistics.mean(recommendation_reviews)
            if recommendation_reviews
            else None
        ),
        latency_sample_count=len(latencies),
        median_latency_ms=float(statistics.median(latencies)) if latencies else None,
        p95_latency_ms=_percentile(latencies, 0.95),
        token_sample_count=len(token_pairs),
        total_input_tokens=(
            sum(pair[0] for pair in token_pairs) if token_pairs else None
        ),
        total_output_tokens=(
            sum(pair[1] for pair in token_pairs) if token_pairs else None
        ),
        cost_sample_count=len(costs),
        total_cost_usd=sum(costs) if costs else None,
        state_accuracy=_rate(state_correct_count, state_sample_count),
        state_sample_count=state_sample_count,
        labeled_state_accuracy=_rate(
            labeled_state_correct_count, labeled_state_sample_count
        ),
        labeled_state_sample_count=labeled_state_sample_count,
        labeled_state_correct_count=labeled_state_correct_count,
        ask_search_accuracy=_rate(
            ask_search_correct_count,
            ask_search_sample_count,
        ),
        ask_search_sample_count=ask_search_sample_count,
        invented_item_count=(
            sum(item_invention_reviews) if item_invention_reviews else None
        ),
        item_invention_review_count=len(item_invention_reviews),
        invented_price_count=(
            sum(price_invention_reviews) if price_invention_reviews else None
        ),
        price_invention_review_count=len(price_invention_reviews),
        mean_latency_ms=statistics.mean(latencies) if latencies else None,
        state_correct_count=state_correct_count,
        ask_search_expected_count=ask_search_expected_count,
        ask_search_correct_count=ask_search_correct_count,
    )


def compare_runs(
    cases: list[ConversationCase],
    runs: dict[str, list[ConversationObservation]],
) -> dict[str, ConversationEvaluationSummary]:
    if len(runs) < 2:
        raise ValueError("At least two named model runs are required for comparison.")
    if any(not name.strip() for name in runs):
        raise ValueError("Model run names must be non-empty.")
    return {name: evaluate(cases, values) for name, values in runs.items()}


def _parse_run(value: str) -> tuple[str, Path]:
    name, separator, path = value.partition("=")
    if not separator or not name.strip() or not path.strip():
        raise argparse.ArgumentTypeError("Runs must use MODEL_NAME=OBSERVATIONS.jsonl.")
    return name.strip(), Path(path.strip())


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Validate SOFRA evaluation schemas or compare recorded runs; "
            "does not call an LLM."
        )
    )
    parser.add_argument("--cases", required=True, type=Path)
    parser.add_argument(
        "--run",
        action="append",
        type=_parse_run,
        metavar="MODEL=JSONL",
    )
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--holdout", type=Path)
    parser.add_argument("--single-turn-cases", type=Path)
    arguments = parser.parse_args()
    if arguments.validate_only:
        if arguments.run:
            parser.error("--run cannot be used with --validate-only.")
        if arguments.single_turn_cases is None:
            parser.error(
                "--validate-only requires --single-turn-cases."
            )
        try:
            dev_cases = load_cases(arguments.cases)
            if not 80 <= len(dev_cases) <= 84:
                raise ValueError(
                    "The dev conversation set must contain 80 to 84 cases."
                )
            single_turn_cases = load_single_turn_cases(
                arguments.single_turn_cases
            )
            holdout_cases = None
            if arguments.holdout is not None:
                holdout_cases = load_cases(arguments.holdout)
                validate_dataset_split(dev_cases, holdout_cases)
        except ValueError as error:
            parser.error(str(error))

        dev_categories = Counter(
            category
            for case in dev_cases
            for category in case.scenario_categories
        )
        summary = {
            "validation": "passed",
            "dev": {
                "conversation_count": len(dev_cases),
                "turn_count": sum(len(case.turns) for case in dev_cases),
                "multi_turn_count": sum(
                    len(case.turns) >= 2 for case in dev_cases
                ),
                "three_to_five_turn_count": sum(
                    3 <= len(case.turns) <= 5 for case in dev_cases
                ),
                "scenario_category_counts": dict(sorted(dev_categories.items())),
            },
            "single_turn_cases": len(single_turn_cases),
            "model_metrics": "unavailable; no model was run",
        }
        if holdout_cases is None:
            summary["holdout_validation"] = "skipped; holdout file was not opened"
        else:
            summary["holdout"] = {
                "conversation_count": len(holdout_cases),
                "turn_count": sum(len(case.turns) for case in holdout_cases),
                "multi_turn_count": sum(
                    len(case.turns) >= 2 for case in holdout_cases
                ),
                "three_to_five_turn_count": sum(
                    3 <= len(case.turns) <= 5 for case in holdout_cases
                ),
                "content_reviewed_for_development": False,
                "model_run": False,
            }
            summary["total_conversations"] = len(dev_cases) + len(holdout_cases)
        print(
            json.dumps(
                summary,
                ensure_ascii=True,
                indent=2,
                allow_nan=False,
            )
        )
        return 0

    if arguments.holdout is not None or arguments.single_turn_cases is not None:
        parser.error("--holdout and --single-turn-cases require --validate-only.")
    if len(arguments.run or []) < 2:
        parser.error("Provide at least two --run values to compare models.")
    names = [name for name, _ in arguments.run]
    if len(names) != len(set(names)):
        parser.error("Model names in --run must be unique.")
    try:
        summaries = compare_runs(
            load_cases(arguments.cases),
            {
                name: load_observations(path)
                for name, path in arguments.run
            },
        )
    except ValueError as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "metric_definitions": {
                    "state_accuracy": (
                        "Exact state_after matches / turns with both expected "
                        "and observed states."
                    ),
                    "ask_search_accuracy": (
                        "Exact action matches / turns with expected ask/search "
                        "and an observed action; update/refuse gold turns are "
                        "excluded, while observed update/refuse on an eligible "
                        "turn count as incorrect."
                    ),
                    "invented_items_and_prices": (
                        "Counts manually reviewed invented_items/invented_prices "
                        "labels; null means there were no reviewed observations."
                    ),
                    "latency": (
                        "Mean and nearest-rank p95 from supplied latency_ms "
                        "observations only."
                    ),
                },
                "models": {
                    name: asdict(summary) for name, summary in summaries.items()
                },
            },
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
