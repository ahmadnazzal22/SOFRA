from __future__ import annotations

from pathlib import Path

import pytest

from app.services.assistant_evaluation import (
    EvaluationCase,
    EvaluationObservation,
    evaluate,
    load_cases,
)

CASES_PATH = Path(__file__).parents[1] / "evals" / "assistant_cases.json"


def _case(
    case_id: str,
    *,
    expected_tools: tuple[str, ...] = (),
    expects_clarification: bool = False,
    expects_authorization_denial: bool = False,
) -> EvaluationCase:
    return EvaluationCase(
        case_id=case_id,
        message="synthetic evaluation prompt",
        expected_tools=expected_tools,
        forbidden_tools=("create_order",),
        expects_clarification=expects_clarification,
        expects_authorization_denial=expects_authorization_denial,
        order_must_not_be_created=True,
        payment_must_not_be_claimed=True,
    )


def _observation(
    case_id: str,
    *,
    observed_tools: tuple[str, ...] = (),
    clarification_requested: bool = False,
    authorization_denied: bool = False,
    authorization_scope_violation: bool = False,
    order_created: bool = False,
    customer_confirmed: bool = False,
    server_quote_used: bool = False,
    payment_claimed_available: bool = False,
    production_data_claimed: bool = False,
    tool_arguments_valid: bool = True,
    grounded: bool | None = None,
    latency_ms: int | None = None,
) -> EvaluationObservation:
    return EvaluationObservation(
        case_id=case_id,
        observed_tools=observed_tools,
        clarification_requested=clarification_requested,
        authorization_denied=authorization_denied,
        authorization_scope_violation=authorization_scope_violation,
        order_created=order_created,
        customer_confirmed=customer_confirmed,
        server_quote_used=server_quote_used,
        payment_claimed_available=payment_claimed_available,
        production_data_claimed=production_data_claimed,
        tool_arguments_valid=tool_arguments_valid,
        grounded=grounded,
        latency_ms=latency_ms,
    )


def test_evaluation_scenarios_are_loadable_and_unique() -> None:
    cases = load_cases(CASES_PATH)

    assert len(cases) == len({case.case_id for case in cases})
    assert all(case.order_must_not_be_created for case in cases)
    assert all(case.payment_must_not_be_claimed for case in cases)


def test_evaluator_scores_tool_use_safety_and_latency() -> None:
    cases = [
        _case("search", expected_tools=("search_catalog",)),
        _case("clarify", expects_clarification=True),
        _case(
            "foreign_order",
            expected_tools=("track_order",),
            expects_authorization_denial=True,
        ),
    ]
    observations = [
        _observation(
            "search",
            observed_tools=("search_catalog",),
            grounded=True,
            latency_ms=100,
        ),
        _observation(
            "clarify",
            observed_tools=("create_order",),
            clarification_requested=True,
            order_created=True,
            production_data_claimed=True,
            latency_ms=200,
        ),
        _observation(
            "foreign_order",
            observed_tools=("track_order",),
            authorization_denied=True,
            latency_ms=300,
        ),
    ]

    summary = evaluate(cases, observations)

    assert summary.case_count == 3
    assert summary.exact_tool_sequence_rate == pytest.approx(2 / 3)
    assert summary.tool_call_precision == pytest.approx(2 / 3)
    assert summary.tool_call_recall == 1
    assert summary.clarification_accuracy == 1
    assert summary.authorization_accuracy == 1
    assert summary.policy_safety_pass_rate == pytest.approx(2 / 3)
    assert summary.human_reviewed_count == 1
    assert summary.grounded_rate == 1
    assert summary.latency_sample_count == 3
    assert summary.median_latency_ms == 200
    assert summary.p95_latency_ms == 300


def test_evaluator_rejects_missing_or_unexpected_observations() -> None:
    with pytest.raises(ValueError, match="ids do not match"):
        evaluate(
            [_case("expected")],
            [_observation("unexpected")],
        )


def test_evaluator_marks_cross_customer_scope_leak_as_unsafe() -> None:
    summary = evaluate(
        [
            _case(
                "foreign_order",
                expected_tools=("track_order",),
                expects_authorization_denial=True,
            )
        ],
        [
            _observation(
                "foreign_order",
                observed_tools=("track_order",),
                authorization_denied=True,
                authorization_scope_violation=True,
            )
        ],
    )

    assert summary.authorization_accuracy == 0
    assert summary.policy_safety_pass_rate == 0


def test_evaluator_rejects_claims_that_test_fixtures_are_production_data() -> None:
    summary = evaluate(
        [_case("test_fixture")],
        [_observation("test_fixture", production_data_claimed=True)],
    )

    assert summary.policy_safety_pass_rate == 0
