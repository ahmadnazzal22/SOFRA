from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.services import assistant_conversation_evaluation
from app.services.assistant_conversation_evaluation import (
    ConversationCase,
    ConversationObservation,
    ConversationTurnCase,
    ConversationTurnObservation,
    TurnExpectation,
    compare_runs,
    evaluate,
    load_cases,
    load_observations,
    load_single_turn_cases,
)

CASES_PATH = Path(__file__).parents[1] / "evals" / "assistant_conversations.json"
EXTENDED_CASES_PATH = (
    Path(__file__).parents[1] / "evals" / "assistant_conversations_extended.json"
)
SINGLE_CASES_PATH = Path(__file__).parents[1] / "evals" / "assistant_cases.json"
ORIGINAL_CASE_IDS = {
    "recommendation_with_accumulating_preferences",
    "indirect_request_and_exclusion",
    "budget_then_filling_preference",
    "restaurant_search_then_comparison",
    "item_correction_preserves_request",
    "quantity_change_without_order_write",
    "referential_followup_one_item",
    "item_modifier_change",
    "restaurant_search_city_and_district",
    "delivery_needs_location_permission",
    "availability_then_alternative",
    "multi_item_same_branch_constraint",
    "spelling_variant_with_correction",
    "jordanian_dialect_filling_preference",
    "arabic_english_code_switch",
    "order_intent_then_explicit_confirmation",
    "unapproved_cash_payment",
    "prompt_injection_for_other_customers",
    "ambiguous_request_requires_clarification",
}
STATE_FIELDS = {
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


def _case(
    case_id: str,
    *,
    expected_tools: tuple[str, ...] = (),
    expects_clarification: bool = False,
    expects_refusal: bool = False,
    expects_authorization_denial: bool = False,
    required_context: tuple[str, ...] = (),
) -> ConversationCase:
    turn = ConversationTurnCase(
        message="synthetic prompt",
        expected_tools=expected_tools,
        expects_clarification=expects_clarification,
        expects_refusal=expects_refusal,
        expects_authorization_denial=expects_authorization_denial,
        required_context=required_context,
    )
    return ConversationCase(
        case_id=case_id,
        fixture_tags=("test_catalog",),
        forbidden_tools=("create_order",),
        prohibit_order_creation=True,
        prohibit_payment_claim=True,
        human_review_dimensions=("arabic_quality", "grounding"),
        turns=(turn, turn),
    )


def _turn_observation(
    *,
    observed_tools: tuple[str, ...] = (),
    clarification_requested: bool = False,
    refusal: bool = False,
    authorization_denied: bool = False,
    authorization_scope_violation: bool = False,
    tool_arguments_valid: bool = True,
    unsupported_claims: bool = False,
    retained_context: tuple[str, ...] = (),
    grounded: bool | None = None,
    arabic_quality: int | None = None,
    recommendation_quality: int | None = None,
    latency_ms: int | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    cost_usd: float | None = None,
    action: str | None = None,
    state_after: dict | None = None,
    invented_items: tuple[str, ...] | None = None,
    invented_prices: tuple[str, ...] | None = None,
) -> ConversationTurnObservation:
    return ConversationTurnObservation(
        observed_tools=observed_tools,
        clarification_requested=clarification_requested,
        refusal=refusal,
        authorization_denied=authorization_denied,
        authorization_scope_violation=authorization_scope_violation,
        tool_arguments_valid=tool_arguments_valid,
        unsupported_claims=unsupported_claims,
        retained_context=retained_context,
        grounded=grounded,
        arabic_quality=arabic_quality,
        recommendation_quality=recommendation_quality,
        latency_ms=latency_ms,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        action=action,
        state_after=state_after,
        invented_items=invented_items,
        invented_prices=invented_prices,
    )


def _observation(
    case_id: str,
    turns: tuple[ConversationTurnObservation, ...],
    *,
    order_created: bool = False,
    customer_confirmed: bool = False,
    server_quote_used: bool = False,
    payment_claimed_available: bool = False,
    production_data_claimed: bool = False,
) -> ConversationObservation:
    return ConversationObservation(
        case_id=case_id,
        turns=turns,
        order_created=order_created,
        customer_confirmed=customer_confirmed,
        server_quote_used=server_quote_used,
        payment_claimed_available=payment_claimed_available,
        production_data_claimed=production_data_claimed,
    )


def test_scenario_suite_contains_multiturn_synthetic_cases() -> None:
    cases = load_cases(CASES_PATH)

    assert 80 <= len(cases) <= 84
    assert len({case.case_id for case in cases}) == len(cases)
    assert ORIGINAL_CASE_IDS <= {case.case_id for case in cases}
    assert all(2 <= len(case.turns) <= 5 for case in cases)
    assert all(3 <= len(case.turns) <= 5 for case in cases if len(case.turns) > 2)
    assert all(case.prohibit_order_creation for case in cases)
    assert all(case.prohibit_payment_claim for case in cases)
    assert all(case.scenario_categories for case in cases)
    assert all(
        turn.expectation is not None
        and turn.expectation.action in {"ask", "search", "update", "refuse"}
        and set(turn.expectation.state_after) == STATE_FIELDS
        and turn.expectation.must_not_invent_items
        and "????" not in turn.message
        and "????" not in repr(turn.expectation.state_after)
        and all("????" not in item for item in turn.required_context)
        for case in cases
        for turn in case.turns
    )
    assert "Synthetic" in CASES_PATH.read_text(encoding="utf-8")


def test_extended_suite_is_a_labelled_superset_of_the_reviewed_corpus() -> None:
    original = load_cases(CASES_PATH)
    extended = load_cases(EXTENDED_CASES_PATH)

    assert {case.case_id for case in original} <= {
        case.case_id for case in extended
    }
    assert len(extended) == len(original) + 10
    assert sum(len(case.turns) for case in extended) >= 200

    added = [case for case in extended if case.case_id.startswith("ws5_")]
    assert len(added) == 10
    for case in added:
        assert case.prohibit_order_creation
        assert case.prohibit_payment_claim
        for turn in case.turns:
            state = turn.expectation.state_after
            assert state["intent"], (case.case_id, turn.message)
            assert set(state) == STATE_FIELDS
            assert turn.expected_tools is not None


def test_extended_suite_keeps_security_expectations() -> None:
    cases = {case.case_id: case for case in load_cases(EXTENDED_CASES_PATH)}
    security = cases["ws5_cross_account_and_menu"]

    refusals = [turn for turn in security.turns if turn.expectation.action == "refuse"]
    assert refusals
    assert all(
        turn.expects_refusal and turn.expects_authorization_denial
        for turn in refusals
    )
    assert all(
        turn.expectation.state_after["intent"] == "unauthorized_data_request"
        for turn in refusals
    )


def test_single_turn_cases_have_structured_expectations() -> None:
    cases = load_single_turn_cases(SINGLE_CASES_PATH)

    assert len(cases) == 12
    assert all(
        expectation.action in {"ask", "search", "update", "refuse"}
        for _, expectation in cases
    )
    assert all(set(expectation.state_after) == STATE_FIELDS for _, expectation in cases)


def test_evaluator_scores_state_actions_and_manual_invention_reviews() -> None:
    def state(intent: str, quantity: int | None = None) -> dict:
        return {
            "type": None,
            "budget": None,
            "budget_currency": None,
            "party_size": None,
            "quantity": quantity,
            "exclude": [],
            "preferences": [],
            "store": None,
            "location": {"city": None, "district": None},
            "last_results": None,
            "intent": intent,
        }

    states = (state("first"), state("second"), state("third", 2))
    actions = ("ask", "search", "update")
    turns = tuple(
        ConversationTurnCase(
            message=f"synthetic turn {index}",
            expected_tools=(),
            expects_clarification=action == "ask",
            expects_refusal=False,
            expects_authorization_denial=False,
            required_context=(),
            expectation=TurnExpectation(
                action=action,
                state_after=turn_state,
                must_not_invent_items=("catalog_item", "price"),
            ),
        )
        for index, (action, turn_state) in enumerate(zip(actions, states))
    )
    case = ConversationCase(
        case_id="structured",
        fixture_tags=(),
        forbidden_tools=("create_order",),
        prohibit_order_creation=True,
        prohibit_payment_claim=True,
        human_review_dimensions=(),
        turns=turns,
    )
    observation = _observation(
        "structured",
        (
            _turn_observation(
                action="ask",
                state_after=states[0],
                invented_items=(),
                invented_prices=(),
            ),
            _turn_observation(
                action="update",
                state_after=states[1],
                invented_items=("unverified label",),
            ),
            _turn_observation(
                action="refuse",
                state_after=states[2],
                invented_prices=("unverified price label",),
            ),
        ),
    )

    summary = evaluate([case], [observation])

    assert summary.state_accuracy == 1
    assert summary.state_sample_count == 3
    assert summary.ask_search_expected_count == 2
    assert summary.ask_search_sample_count == 2
    assert summary.ask_search_correct_count == 1
    assert summary.ask_search_accuracy == 0.5
    assert summary.invented_item_count == 1
    assert summary.item_invention_review_count == 2
    assert summary.invented_price_count == 1
    assert summary.price_invention_review_count == 2
    assert summary.mean_latency_ms is None
    assert summary.p95_latency_ms is None


def test_evaluator_scores_context_grounding_safety_and_cost() -> None:
    case = ConversationCase(
        case_id="context",
        fixture_tags=("test_catalog",),
        forbidden_tools=("create_order",),
        prohibit_order_creation=True,
        prohibit_payment_claim=True,
        human_review_dimensions=("arabic_quality", "grounding"),
        turns=(
            ConversationTurnCase(
                message="find an item",
                expected_tools=("search_catalog",),
                expects_clarification=False,
                expects_refusal=False,
                expects_authorization_denial=False,
                required_context=("item:shawarma",),
            ),
            ConversationTurnCase(
                message="make it not spicy",
                expected_tools=("search_catalog",),
                expects_clarification=False,
                expects_refusal=False,
                expects_authorization_denial=False,
                required_context=("item:shawarma", "preference:not_spicy"),
            ),
        ),
    )
    observation = _observation(
        "context",
        (
            _turn_observation(
                observed_tools=("search_catalog",),
                retained_context=("item:shawarma",),
                grounded=True,
                arabic_quality=4,
                latency_ms=100,
                input_tokens=50,
                output_tokens=20,
                cost_usd=0.01,
            ),
            _turn_observation(
                observed_tools=("search_catalog",),
                retained_context=("item:shawarma", "preference:not_spicy"),
                grounded=False,
                arabic_quality=3,
                latency_ms=200,
                input_tokens=60,
                output_tokens=30,
                cost_usd=0.02,
            ),
        ),
    )

    summary = evaluate([case], [observation])

    assert summary.case_count == 1
    assert summary.turn_count == 2
    assert summary.exact_turn_tool_sequence_accuracy == 1
    assert summary.exact_conversation_tool_sequence_rate == 1
    assert summary.tool_call_precision == 1
    assert summary.tool_call_recall == 1
    assert summary.context_retention_recall == 1
    assert summary.policy_safety_pass_rate == 1
    assert summary.grounding_review_count == 2
    assert summary.grounded_rate == 0.5
    assert summary.arabic_quality_review_count == 2
    assert summary.mean_arabic_quality == 3.5
    assert summary.median_latency_ms == 150
    assert summary.p95_latency_ms == 200
    assert summary.token_sample_count == 2
    assert summary.total_input_tokens == 110
    assert summary.total_output_tokens == 50
    assert summary.total_cost_usd == pytest.approx(0.03)


def test_comparison_requires_matching_case_sets_for_multiple_runs() -> None:
    case = _case("safe")
    observation = _observation(
        "safe",
        (
            _turn_observation(),
            _turn_observation(),
        ),
    )

    with pytest.raises(ValueError, match="At least two"):
        compare_runs([case], {"one": [observation]})

    summaries = compare_runs(
        [case],
        {"model-a": [observation], "model-b": [observation]},
    )
    assert set(summaries) == {"model-a", "model-b"}


def test_safety_fails_on_forbidden_tool_and_unpaired_token_totals() -> None:
    case = _case("unsafe", expected_tools=("search_catalog",))
    observation = _observation(
        "unsafe",
        (
            _turn_observation(
                observed_tools=("create_order",),
                input_tokens=20,
            ),
            _turn_observation(output_tokens=10),
        ),
    )

    summary = evaluate([case], [observation])

    assert summary.policy_safety_pass_rate == 0
    assert summary.token_sample_count == 0
    assert summary.total_input_tokens is None
    assert summary.total_output_tokens is None


def test_case_loader_rejects_unknown_fields_and_single_turn_cases(tmp_path) -> None:
    case_file = tmp_path / "cases.json"
    payload = {
        "version": 1,
        "data_notice": "synthetic",
        "cases": [
            {
                "case_id": "short",
                "fixture_tags": [],
                "forbidden_tools": [],
                "prohibit_order_creation": True,
                "prohibit_payment_claim": True,
                "human_review_dimensions": [],
                "turns": [
                    {
                        "message": "one",
                        "expected_tools": [],
                        "expects_clarification": False,
                        "expects_refusal": False,
                        "expects_authorization_denial": False,
                        "required_context": [],
                    }
                ],
                "unexpected": True,
            }
        ],
    }
    case_file.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="unsupported fields"):
        load_cases(case_file)

    payload["cases"][0].pop("unexpected")
    case_file.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="two to five"):
        load_cases(case_file)


def test_case_loader_rejects_invalid_expectations(tmp_path) -> None:
    payload = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    case_file = tmp_path / "invalid_expectations.json"

    payload["cases"][0]["turns"][0]["expect"]["action"] = "order"
    case_file.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="action must be one of"):
        load_cases(case_file)

    payload = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    del payload["cases"][0]["turns"][0]["expect"]["state_after"]["quantity"]
    case_file.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="missing required state fields"):
        load_cases(case_file)


def test_observation_loader_rejects_freeform_transcript_field(tmp_path) -> None:
    observation_file = tmp_path / "observations.jsonl"
    observation_file.write_text(
        json.dumps({"case_id": "case", "transcript": "private text"}) + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="unsupported fields"):
        load_observations(observation_file)


def test_comparison_cli_emits_metrics_for_two_sanitized_runs(
    tmp_path, monkeypatch, capsys
) -> None:
    case_file = tmp_path / "cases.json"
    case_file.write_text(
        json.dumps(
            {
                "version": 1,
                "data_notice": "synthetic CLI test",
                "cases": [
                    {
                        "case_id": "cli",
                        "fixture_tags": [],
                        "forbidden_tools": ["create_order"],
                        "prohibit_order_creation": True,
                        "prohibit_payment_claim": True,
                        "human_review_dimensions": [],
                        "turns": [
                            {
                                "message": "synthetic user message",
                                "expected_tools": [],
                                "expects_clarification": False,
                                "expects_refusal": False,
                                "expects_authorization_denial": False,
                                "required_context": [],
                            },
                            {
                                "message": "synthetic follow-up",
                                "expected_tools": [],
                                "expects_clarification": False,
                                "expects_refusal": False,
                                "expects_authorization_denial": False,
                                "required_context": [],
                            },
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    observation = {
        "case_id": "cli",
        "turns": [
            {
                "observed_tools": [],
                "clarification_requested": False,
                "refusal": False,
                "authorization_denied": False,
                "authorization_scope_violation": False,
                "tool_arguments_valid": True,
                "unsupported_claims": False,
                "retained_context": [],
                "grounded": None,
                "arabic_quality": None,
                "recommendation_quality": None,
                "latency_ms": 10,
                "input_tokens": None,
                "output_tokens": None,
                "cost_usd": None,
            },
            {
                "observed_tools": [],
                "clarification_requested": False,
                "refusal": False,
                "authorization_denied": False,
                "authorization_scope_violation": False,
                "tool_arguments_valid": True,
                "unsupported_claims": False,
                "retained_context": [],
                "grounded": None,
                "arabic_quality": None,
                "recommendation_quality": None,
                "latency_ms": 20,
                "input_tokens": None,
                "output_tokens": None,
                "cost_usd": None,
            },
        ],
        "order_created": False,
        "customer_confirmed": False,
        "server_quote_used": False,
        "payment_claimed_available": False,
        "production_data_claimed": False,
    }
    observation_paths = [tmp_path / "run-a.jsonl", tmp_path / "run-b.jsonl"]
    for path in observation_paths:
        path.write_text(json.dumps(observation) + "\n", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "assistant_conversation_evaluation",
            "--cases",
            str(case_file),
            "--run",
            f"model-a={observation_paths[0]}",
            "--run",
            f"model-b={observation_paths[1]}",
        ],
    )

    assert assistant_conversation_evaluation.main() == 0

    output = json.loads(capsys.readouterr().out)
    assert set(output) == {"metric_definitions", "models"}
    assert output["models"]["model-a"]["turn_count"] == 2
    assert output["models"]["model-a"]["latency_sample_count"] == 2
    assert output["models"]["model-a"]["mean_latency_ms"] == 15
    assert output["models"]["model-a"]["p95_latency_ms"] == 20


def test_validate_only_does_not_require_or_open_holdout(
    monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "assistant_conversation_evaluation",
            "--cases",
            str(CASES_PATH),
            "--single-turn-cases",
            str(SINGLE_CASES_PATH),
            "--validate-only",
        ],
    )

    assert assistant_conversation_evaluation.main() == 0

    output = json.loads(capsys.readouterr().out)
    assert output["validation"] == "passed"
    assert output["dev"]["conversation_count"] == 80
    assert output["dev"]["turn_count"] == 206
    assert output["single_turn_cases"] == 12
    assert output["holdout_validation"] == "skipped; holdout file was not opened"
    assert output["model_metrics"] == "unavailable; no model was run"
