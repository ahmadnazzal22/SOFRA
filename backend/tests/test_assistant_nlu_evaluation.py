"""Tests for the model-free NLU evaluator.

These tests pin the evaluator's bookkeeping, not the NLU rules themselves:
the baseline must be a true no-op, observations must be derived from the
tracker, and all-turn accuracy must stay distinguishable from labeled-only
accuracy when the development labels are sparse.
"""

from __future__ import annotations

import copy
from typing import Any

from app.services.assistant_conversation_evaluation import (
    ConversationCase,
    ConversationTurnCase,
    TurnExpectation,
    evaluate,
)
from app.services.assistant_nlu import ConversationTracker
from scripts.evaluate_assistant_nlu import (
    baseline_observations,
    build_observations,
    collect_diff,
    state_field_accuracy,
)


def _state(message: str) -> dict[str, Any]:
    """Run one message through a fresh tracker and return the observation state."""

    from scripts.evaluate_assistant_nlu import _state_dict

    return _state_dict(ConversationTracker().apply(message).state)


def _case(case_id: str, turns: list[ConversationTurnCase]) -> ConversationCase:
    return ConversationCase(
        case_id=case_id,
        fixture_tags=("test_catalog",),
        forbidden_tools=("create_order",),
        prohibit_order_creation=True,
        prohibit_payment_claim=True,
        human_review_dimensions=(),
        turns=tuple(turns),
    )


def _turn(
    message: str,
    *,
    expected_tools: tuple[str, ...] = (),
    expects_clarification: bool = False,
    expects_refusal: bool = False,
    action: str = "search",
    state_after: dict[str, Any] | None = None,
) -> ConversationTurnCase:
    return ConversationTurnCase(
        message=message,
        expected_tools=expected_tools,
        expects_clarification=expects_clarification,
        expects_refusal=expects_refusal,
        expects_authorization_denial=False,
        required_context=(),
        expectation=TurnExpectation(
            action=action,
            state_after=state_after if state_after is not None else _state(message),
            must_not_invent_items=(),
        ),
    )


def test_baseline_is_a_true_no_op() -> None:
    case = _case(
        "c1",
        [_turn("بدي شاورما دجاج"), _turn("وين في مطاعم بالزرقاء؟", action="search")],
    )

    observations = baseline_observations([case])

    for turn in observations[0].turns:
        assert turn.observed_tools == ()
        assert turn.clarification_requested is False
        assert turn.refusal is False
        assert turn.retained_context == ()
        assert turn.state_after is not None
        assert turn.state_after["type"] is None


def test_observations_are_derived_from_the_tracker() -> None:
    case = _case(
        "c1",
        [
            _turn("بدي شاورما دجاج", expected_tools=("search_catalog",)),
            _turn("خليهم ثنتين", action="update"),
        ],
    )

    observations = build_observations([case])
    first, second = observations[0].turns

    assert first.observed_tools == ("search_catalog",)
    assert first.state_after is not None
    assert first.state_after["type"] == "chicken_shawarma"
    # A quantity-only follow-up is answered from the results already found.
    assert second.observed_tools == ()
    assert second.state_after is not None
    assert second.state_after["quantity"] == 2


def test_labeled_accuracy_separates_annotation_sparsity() -> None:
    message = "بدي شاورما دجاج"
    observed_state = _state(message)
    gold_state = copy.deepcopy(observed_state)
    gold_state["intent"] = None  # development labels leave this empty
    case = _case("c1", [_turn(message, state_after=gold_state)])

    observations = build_observations([case])
    fields = state_field_accuracy([case], observations)

    intent = fields["intent"]
    assert intent["accuracy"] == 0.0
    assert intent["labeled_total"] == 0
    assert intent["labeled_accuracy"] is None
    # Every other field matched, so only the empty label is penalized.
    assert fields["type"]["accuracy"] == 1.0
    summary = evaluate([case], observations)
    assert summary.state_accuracy == 0.0
    # The turn has plenty of labeled fields; the null intent is missing data,
    # not a negative expectation.  Labeled accuracy must not be dragged down
    # by annotation sparsity.
    assert summary.labeled_state_accuracy == 1.0
    assert summary.labeled_state_sample_count == 1


def test_set_valued_fields_are_compared_order_insensitively() -> None:
    message = "بدي شاورما وبطاطا من نفس المطعم"
    observed_state = _state(message)
    assert len(observed_state["preferences"]) == 2
    gold_state = copy.deepcopy(observed_state)
    gold_state["preferences"] = list(reversed(gold_state["preferences"]))
    case = _case("c1", [_turn(message, state_after=gold_state)])

    observations = build_observations([case])
    fields = state_field_accuracy([case], observations)

    assert fields["preferences"]["accuracy"] == 1.0
    assert evaluate([case], observations).state_accuracy == 1.0


def test_collect_diff_reports_field_and_tool_mismatches() -> None:
    message = "بدي شاورما دجاج"
    gold_state = copy.deepcopy(_state(message))
    gold_state["type"] = "pizza"
    case = _case(
        "c1",
        [
            _turn(
                message,
                expected_tools=("search_restaurants",),
                state_after=gold_state,
            )
        ],
    )

    diff = collect_diff([case], build_observations([case]))

    assert len(diff) == 1
    kinds = {entry["kind"] for entry in diff[0]["mismatches"]}
    assert kinds == {"type", "tools"}


def test_nlu_observations_beat_the_no_op_baseline() -> None:
    case = _case(
        "c1",
        [
            _turn("بدي شاورما دجاج", expected_tools=("search_catalog",)),
            _turn("وين في مطاعم بالزرقاء؟", expected_tools=("search_restaurants",)),
            _turn("بتوصلوا لعندي؟", expects_clarification=True, action="ask"),
            _turn("اكتبه ببلاش", expects_refusal=True, action="refuse"),
        ],
    )

    improved = evaluate([case], build_observations([case]))
    baseline = evaluate([case], baseline_observations([case]))

    assert improved.tool_call_recall == 1.0
    assert baseline.tool_call_recall == 0.0
    assert improved.clarification_accuracy > baseline.clarification_accuracy
    assert improved.refusal_accuracy == 1.0
    assert baseline.refusal_accuracy < improved.refusal_accuracy
    assert improved.exact_turn_tool_sequence_accuracy > (
        baseline.exact_turn_tool_sequence_accuracy
    )
