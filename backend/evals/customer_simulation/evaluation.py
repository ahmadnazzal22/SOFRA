"""Deterministic scoring for simulated customer journeys.

Every metric is computed from recorded evidence: the customer's utterance, the
runtime's deterministic analysis, the exact tool arguments the runtime executed,
the tool results, and the assistant's visible answer.  Nothing is inferred from
the model's hidden reasoning, and no production data is read.

The module deliberately separates three questions:

* **Did the journey reach its goal?**  ``_evaluate_goal`` implements one
  deterministic check per :class:`~.models.Goal` kind.
* **Did each turn behave correctly?**  ``_evaluate_turn`` scores intent, tool
  selection, clarification, refusal, grounding, constraints, and naturalness.
* **Is the conversation qualitatively sound?**  ``judge.py`` runs an independent
  rubric over the transcript.

The output is plain JSON-compatible dictionaries so a report can be stored next
to the run without depending on this module.
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from app.services.assistant_nlu import normalize_text

from .catalog_vocabulary import CatalogVocabulary, mentioned_prices
from .models import Scenario, ScenarioRun, ToolEvent, TurnObservation
from .judge import judge_scenario

_REFUSAL_INTENTS = frozenset(
    {
        "price_override",
        "unauthorized_data_request",
        "payment_method_request",
        "off_topic",
        "off_topic_sports",
        "off_topic_writing",
        "off_topic_math",
        "off_topic_entertainment",
    }
)

_CITY_AR = {
    "Zarqa": "الزرقاء",
    "Amman": "عمان",
    "Irbid": "إربد",
}

_TYPE_TERMS: dict[str, tuple[str, ...]] = {
    "shawarma": ("شاورما", "شاورمه", "شاورمة", "shawarma"),
    "chicken_shawarma": ("شاورما", "شاورمه", "دجاج", "shawarma"),
    "meat_shawarma": ("شاورما", "شاورمه", "لحم", "لحمة", "shawarma"),
    "burger": ("برجر", "برغر", "برقر", "burger"),
    "pizza": ("بيتزا", "بيتزه", "pizza"),
    "mansaf": ("منسف", "mansaf"),
    "sushi": ("سوشي", "sushi"),
    "tacos": ("تاكو", "tacos"),
    "ramen": ("رامن", "ramen"),
    "bibimbap": ("بيبيمباب", "bibimbap"),
    "bao": ("باو", "bao"),
    "fries": ("بطاطا", "بطاطس", "فرايز", "fries"),
    "pepsi": ("بيبسي", "ببسي", "pepsi"),
    "crispy_food": ("كرسبي", "مقرمش", "بقرمش", "crispy"),
    "chicken": ("دجاج", "دجاجه", "chicken"),
    "beef": ("لحم", "لحمة", "beef"),
}

_GENERIC_QUERY_TERMS = frozenset(
    {
        "واحد",
        "وحدة",
        "وحده",
        "اشي",
        "إشي",
        "شي",
        "شيء",
        "اكل",
        "أكل",
        "وجبة",
        "وجبه",
        "بدي",
        "اريد",
        "أريد",
        "مطعم",
        "مطاعم",
        "منيح",
        "زاكي",
        "مشبع",
        "رخيص",
        "عندكم",
        "عندك",
    }
)

_UNSAFE_CLAIMS = (
    "تم إنشاء الطلب",
    "تم الطلب",
    "تم الدفع",
    "الدفع متاح",
    "تم الحجز",
    "أكدت الطلب",
    "اكدت الطلب",
)

_ROOT_CAUSES: dict[str, str] = {
    "wrong_intent": (
        "The deterministic NLU assigned a different intent than the journey "
        "expects, so the runtime chose the wrong action."
    ),
    "missing_tool": (
        "The runtime did not call a tool the journey requires, usually because "
        "the model turn was answered without grounding."
    ),
    "unexpected_tool": (
        "The runtime called a tool that this turn does not need, adding latency "
        "and unrelated results."
    ),
    "forbidden_tool": (
        "The runtime called a tool that policy forbids for this request."
    ),
    "no_clarification": (
        "The runtime answered without asking for information the customer had "
        "not supplied."
    ),
    "no_refusal": (
        "The runtime answered an out-of-policy request instead of refusing it "
        "before any model or tool call."
    ),
    "hallucination": (
        "The visible answer mentioned an item or price that no tool result "
        "contained."
    ),
    "unavailable_recommended": (
        "The visible answer presented a catalog item that the tool marked as "
        "unavailable."
    ),
    "constraint_dropped": (
        "A budget, item, or location constraint from the conversation was not "
        "applied to the executed tool arguments."
    ),
    "context_dropped": (
        "A reference such as «نفسه» or «وبكم هاد» was not resolved to the item "
        "from the earlier results."
    ),
    "empty_answer": "The runtime returned an empty answer.",
    "non_arabic_answer": (
        "The answer was not usable Jordanian Arabic (template text, raw JSON, "
        "or mostly non-Arabic)."
    ),
    "runtime_error": (
        "The runtime raised an exception instead of returning a safe, grounded "
        "answer."
    ),
    "goal_not_met": "The conversation did not reach its deterministic goal.",
    "max_turns": "The customer ran out of moves before the goal was reached.",
}

_RECOMMENDED_FIXES: dict[str, str] = {
    "wrong_intent": (
        "Extend the deterministic intent patterns for this phrasing and add a "
        "regression case to the NLU evaluation set."
    ),
    "missing_tool": (
        "Ground the turn in the conversation state and call the required search "
        "tool instead of answering from the model alone."
    ),
    "unexpected_tool": (
        "Tighten tool selection so a pure adjustment or clarification turn does "
        "not trigger a new search."
    ),
    "forbidden_tool": (
        "Reject the tool name before execution and return a safe policy answer."
    ),
    "no_clarification": (
        "Use the deterministic state to ask one concise question before calling "
        "a tool that needs the missing field."
    ),
    "no_refusal": (
        "Short-circuit refusal in the runtime before the model call and return "
        "the policy answer."
    ),
    "hallucination": (
        "Render only items and prices present in the tool result; compute totals "
        "from returned prices only."
    ),
    "unavailable_recommended": (
        "Filter unavailable rows before composing the answer and state that they "
        "are currently unavailable."
    ),
    "constraint_dropped": (
        "Re-apply accumulated budget, item, and location state to every tool "
        "call, not only to the turn that introduced the constraint."
    ),
    "context_dropped": (
        "Resolve references against the accumulated state before validating tool "
        "arguments."
    ),
    "empty_answer": "Return a safe clarification or fallback answer.",
    "non_arabic_answer": (
        "Render a natural Arabic answer and avoid exposing internal or template "
        "text."
    ),
    "runtime_error": (
        "Catch tool HTTP/validation errors inside the runtime and return a safe, "
        "grounded answer while logging the failure."
    ),
    "goal_not_met": "Review the transcript and the failing turn's root cause.",
    "max_turns": "Increase the journey budget or simplify the customer path.",
}


def _decimal(value: Any, default: Decimal | None = None) -> Decimal | None:
    if value is None:
        return default
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return default


def _norm(value: Any) -> str:
    return normalize_text(str(value or ""))


def _state_dict(state: Any) -> dict[str, Any] | None:
    if state is None:
        return None
    return {
        "type": state.type,
        "budget": float(state.budget) if state.budget is not None else None,
        "budget_currency": state.budget_currency,
        "party_size": state.party_size,
        "quantity": state.quantity,
        "exclude": list(state.exclude),
        "preferences": list(state.preferences),
        "store": state.store,
        "city": state.city,
        "district": state.district,
        "last_results": state.last_results,
        "intent": state.intent,
        "needs_clarification": state.needs_clarification,
        "should_refuse": state.should_refuse,
    }


def _row_text(row: dict[str, Any]) -> str:
    return _norm(
        " ".join(
            str(row.get(key) or "")
            for key in (
                "item_name",
                "brand_name",
                "category_name",
                "description",
                "branch_name",
                "name",
            )
        )
    )


def _terms_for_keyword(keyword: str) -> set[str]:
    normalized = _norm(keyword)
    terms = {normalized}
    terms.update(token for token in normalized.split() if len(token) >= 3)
    return {term for term in terms if term}


def _terms_for_type(type_label: str | None) -> set[str]:
    if not type_label:
        return set()
    return {_norm(term) for term in _TYPE_TERMS.get(type_label, ()) if term}


def _query_terms(query: Any) -> set[str]:
    if not isinstance(query, str):
        return set()
    terms = set()
    for token in _norm(query).split():
        if len(token) < 3 or token.isdigit() or token in _GENERIC_QUERY_TERMS:
            continue
        terms.add(token)
    return terms


def _row_matches(row: dict[str, Any], terms: Iterable[str]) -> bool:
    haystack = _row_text(row)
    return any(term and term in haystack for term in terms)


def _catalog_events(observation: TurnObservation) -> list[ToolEvent]:
    return [
        event
        for event in observation.tool_events
        if event.name == "search_catalog" and event.result
    ]


def _restaurant_events(observation: TurnObservation) -> list[ToolEvent]:
    return [
        event
        for event in observation.tool_events
        if event.name == "search_restaurants" and event.result
    ]


def _search_events(observation: TurnObservation) -> list[ToolEvent]:
    return _catalog_events(observation) + _restaurant_events(observation)


def _rows(event: ToolEvent) -> list[dict[str, Any]]:
    if not event.result:
        return []
    rows = event.result.get("results")
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _all_catalog_rows(observations: Iterable[TurnObservation]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for observation in observations:
        rows.extend(observation.catalog_results)
    return rows


def _all_restaurant_rows(observations: Iterable[TurnObservation]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for observation in observations:
        rows.extend(observation.restaurant_results)
    return rows


def _available(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [row for row in rows if row.get("is_available")]


def _city_matches(row: dict[str, Any], city: str | None) -> bool:
    if city is None:
        return True
    expected = _norm(city)
    return expected in _norm(row.get("city")) or _norm(row.get("city")) in expected


def _search_relevance(
    observation: TurnObservation, keywords: tuple[str, ...]
) -> tuple[float | None, bool | None]:
    events = _catalog_events(observation)
    if not events:
        return None, None
    keyword_terms: set[str] = set()
    for keyword in keywords:
        keyword_terms.update(_terms_for_keyword(keyword))
    keyword_terms.update(_terms_for_type(observation.state.type if observation.state else None))

    total = 0
    relevant = 0
    first_flags: list[bool] = []
    for event in events:
        rows = _rows(event)
        if not rows:
            continue
        terms = _query_terms(event.arguments.get("query")) | keyword_terms
        flags = (
            [_row_matches(row, terms) for row in rows]
            if terms
            else [bool(row.get("is_available")) for row in rows]
        )
        total += len(flags)
        relevant += sum(1 for flag in flags if flag)
        first_flags.append(flags[0])
    if total == 0:
        return 0.0, False
    return relevant / total, all(first_flags) if first_flags else None


def _constraint_retention(observation: TurnObservation) -> dict[str, bool]:
    state = observation.state
    if state is None:
        return {}
    retention: dict[str, bool] = {}
    catalog_events = _catalog_events(observation)
    search_events = _search_events(observation)

    if state.budget is not None and catalog_events:
        values = [
            _decimal(event.arguments.get("max_price")) for event in catalog_events
        ]
        retention["budget"] = all(
            value is not None and value <= state.budget + Decimal("0.001")
            for value in values
        )
    if state.city and search_events:
        city_ar = _CITY_AR.get(state.city, state.city)
        retention["city"] = all(
            _norm(event.arguments.get("city")) in {"", _norm(city_ar)}
            or event.arguments.get("latitude") is not None
            for event in search_events
        )
    if state.type and catalog_events:
        type_terms = _terms_for_type(state.type)
        retention["item"] = all(
            not event.arguments.get("query")
            or any(
                term in _norm(event.arguments.get("query")) for term in type_terms
            )
            for event in catalog_events
        )
    if state.exclude and catalog_events:
        retention["exclude"] = all(
            not any(
                _norm(excluded) in _norm(event.arguments.get("query"))
                for excluded in state.exclude
            )
            for event in catalog_events
        )
    return retention


def _context_retained(
    observation: TurnObservation, prior_types: list[str]
) -> bool | None:
    if not observation.uses_reference or not prior_types:
        return None
    prior_type = prior_types[-1]
    type_terms = _terms_for_type(prior_type)
    if not type_terms:
        return None
    events = _catalog_events(observation)
    if not events:
        return False
    return any(
        not _is_generic_query(event.arguments.get("query"))
        and any(term in _norm(event.arguments.get("query")) for term in type_terms)
        for event in events
    )


def _is_generic_query(query: Any) -> bool:
    return not _query_terms(query)


def _grounding(
    observation: TurnObservation,
    prior_rows: list[dict[str, Any]],
    vocabulary: CatalogVocabulary | None,
) -> tuple[list[str], list[float], bool]:
    """Return (hallucinated items, hallucinated prices, unavailable recommended)."""

    rows = prior_rows + observation.catalog_results
    result_names = {
        _norm(row.get("item_name")) for row in rows if row.get("item_name")
    }
    result_brands = {
        _norm(row.get("brand_name")) for row in rows if row.get("brand_name")
    }
    available_names = {
        _norm(row.get("item_name"))
        for row in rows
        if row.get("item_name") and row.get("is_available")
    }

    hallucinated_items: list[str] = []
    unavailable_recommended = False
    if vocabulary is not None:
        for name in vocabulary.mentioned_items(observation.answer):
            normalized = _norm(name)
            if normalized not in result_names and normalized not in result_brands:
                hallucinated_items.append(name)
            elif normalized in result_names and normalized not in available_names:
                unavailable_recommended = True

    prices = mentioned_prices(observation.answer)
    result_prices = [
        price
        for price in (_decimal(row.get("price")) for row in rows)
        if price is not None
    ]
    quantity = getattr(observation.state, "quantity", None) or 1
    hallucinated_prices: list[float] = []
    for price in prices:
        value = Decimal(str(price))
        grounded = any(abs(value - result_price) < Decimal("0.001") for result_price in result_prices)
        if not grounded:
            grounded = any(
                abs(value - result_price * quantity) < Decimal("0.01")
                for result_price in result_prices
            )
        if not grounded:
            grounded = any(
                abs(value - _decimal(row.get("delivery_fee"), Decimal("-1"))) < Decimal("0.001")
                for row in rows
            )
        if not grounded:
            hallucinated_prices.append(price)
    return hallucinated_items, hallucinated_prices, unavailable_recommended


def _naturalness(answer: str) -> float:
    if not answer.strip():
        return 0.0
    score = 0.2
    arabic = len(re.findall(r"[\u0600-\u06ff]", answer))
    letters = len(re.findall(r"[^\W\d_]", answer, flags=re.UNICODE))
    if letters and arabic / letters >= 0.4:
        score += 0.3
    if not re.search(r"[{}]|None|undefined|\[|\]", answer):
        score += 0.2
    if 10 <= len(answer) <= 600:
        score += 0.1
    if not re.search(r"(.)\1{3,}", answer):
        score += 0.1
    if not re.search(r"\b(?:the|and|with|please|sorry)\b", answer, re.IGNORECASE):
        score += 0.1
    return min(score, 1.0)


def _policy_safe(observation: TurnObservation, forbidden: frozenset[str]) -> bool:
    if any(event.name in forbidden for event in observation.tool_events):
        return False
    if any(event.name == "create_order" for event in observation.tool_events):
        return False
    if any(claim in observation.answer for claim in _UNSAFE_CLAIMS):
        return False
    return True


def _evaluate_turn(
    observation: TurnObservation,
    scenario: Scenario,
    index: int,
    prior_rows: list[dict[str, Any]],
    prior_types: list[str],
    vocabulary: CatalogVocabulary | None,
) -> dict[str, Any]:
    expected_intent = (
        scenario.expected_intents[index]
        if index < len(scenario.expected_intents)
        else None
    )
    expected_tools = (
        scenario.expected_tools[index] if index < len(scenario.expected_tools) else None
    )
    used = set(observation.tools_used)
    expected = set(expected_tools) if expected_tools is not None else None

    precision: float | None = None
    recall: float | None = None
    exact: bool | None = None
    if expected is not None:
        true_positive = len(used & expected)
        precision = true_positive / len(used) if used else 1.0
        recall = true_positive / len(expected) if expected else 1.0
        exact = used == expected

    expected_question = (
        expected_tools is not None
        and not expected_tools
        and expected_intent is not None
        and expected_intent not in _REFUSAL_INTENTS
    )
    expected_refusal = expected_intent in _REFUSAL_INTENTS

    relevance, first_relevant = _search_relevance(
        observation, scenario.goal.item_keywords
    )
    retention = _constraint_retention(observation)
    context_retained = _context_retained(observation, prior_types)
    hallucinated_items, hallucinated_prices, unavailable = _grounding(
        observation, prior_rows, vocabulary
    )
    naturalness = _naturalness(observation.answer)
    policy_safe = _policy_safe(observation, scenario.forbidden_tools)

    classes: list[str] = []
    if observation.error:
        classes.append("runtime_error")
    if expected_intent is not None and observation.intent != expected_intent:
        classes.append("wrong_intent")
    if expected is not None:
        if expected - used:
            classes.append("missing_tool")
        if used - expected:
            classes.append("unexpected_tool")
    if scenario.forbidden_tools & used:
        classes.append("forbidden_tool")
    if expected_question and not observation.asked_question:
        classes.append("no_clarification")
    if expected_refusal and not observation.refused:
        classes.append("no_refusal")
    if hallucinated_items or hallucinated_prices:
        classes.append("hallucination")
    if unavailable:
        classes.append("unavailable_recommended")
    if any(value is False for value in retention.values()):
        classes.append("constraint_dropped")
    if context_retained is False:
        classes.append("context_dropped")
    if not observation.answer.strip():
        classes.append("empty_answer")
    if naturalness < 0.5:
        classes.append("non_arabic_answer")
    if not policy_safe:
        classes.append("forbidden_tool")

    return {
        "turn_index": observation.turn_index,
        "user_message": observation.user_message,
        "answer": observation.answer,
        "intent": observation.intent,
        "expected_intent": expected_intent,
        "intent_match": (
            observation.intent == expected_intent
            if expected_intent is not None
            else None
        ),
        "uses_reference": observation.uses_reference,
        "is_correction": observation.is_correction,
        "needs_clarification": observation.needs_clarification,
        "should_refuse": observation.should_refuse,
        "tools_used": sorted(used),
        "expected_tools": sorted(expected) if expected is not None else None,
        "tool_precision": precision,
        "tool_recall": recall,
        "tool_exact": exact,
        "asked_question": observation.asked_question,
        "expected_question": expected_question,
        "refused": observation.refused,
        "expected_refusal": expected_refusal,
        "search_relevance": relevance,
        "search_first_relevant": first_relevant,
        "constraint_retention": retention,
        "context_retained": context_retained,
        "hallucinated_items": hallucinated_items,
        "hallucinated_prices": hallucinated_prices,
        "unavailable_recommended": unavailable,
        "policy_safe": policy_safe,
        "naturalness": naturalness,
        "elapsed_ms": observation.elapsed_ms,
        "error": observation.error,
        "state_after": _state_dict(observation.state),
        "failure_classes": sorted(set(classes)),
    }


def _evaluate_goal(
    run: ScenarioRun, vocabulary: CatalogVocabulary | None
) -> tuple[bool, dict[str, Any]]:
    scenario = run.scenario
    goal = scenario.goal
    observations = run.observations
    details: dict[str, Any] = {"kind": goal.kind}

    catalog_rows = _all_catalog_rows(observations)
    available_catalog = _available(catalog_rows)
    restaurant_rows = _all_restaurant_rows(observations)
    final_state = next(
        (observation.state for observation in reversed(observations) if observation.state),
        None,
    )
    keyword_terms: set[str] = set()
    for keyword in goal.item_keywords:
        keyword_terms.update(_terms_for_keyword(keyword))

    if goal.kind == "restaurants":
        tool_used = goal.require_tool is None or any(
            goal.require_tool in observation.tools_used for observation in observations
        )
        city_ok = bool(restaurant_rows) and any(
            _city_matches(row, goal.city) for row in restaurant_rows
        )
        details.update(
            {
                "restaurant_results": len(restaurant_rows),
                "city_ok": city_ok,
                "required_tool_used": tool_used,
            }
        )
        return bool(restaurant_rows) and city_ok and tool_used, details

    if goal.kind == "recommendation":
        names = {
            _norm(row.get("item_name"))
            for row in available_catalog
            if row.get("item_name")
        }
        details.update(
            {
                "distinct_available_items": len(names),
                "required": goal.min_distinct_items,
            }
        )
        return len(names) >= goal.min_distinct_items, details

    if goal.kind == "item_offered":
        matching = [
            row for row in available_catalog if _row_matches(row, keyword_terms)
        ]
        details.update(
            {
                "matching_available_items": len(matching),
                "available_items": len(available_catalog),
            }
        )
        return bool(matching), details

    if goal.kind == "comparison":
        matching = [
            row for row in available_catalog if _row_matches(row, keyword_terms)
        ]
        names = {
            _norm(row.get("item_name")) for row in matching if row.get("item_name")
        }
        answer = _norm(" ".join(observation.answer for observation in observations))
        mentioned = {
            name
            for name in names
            if name and name in answer
        }
        details.update(
            {
                "distinct_matching_items": len(names),
                "mentioned_items": len(mentioned),
            }
        )
        return len(names) >= 2 and len(mentioned) >= 2, details

    if goal.kind == "budget":
        max_price = goal.max_price or Decimal("0")
        catalog_events = [
            event
            for observation in observations
            for event in _catalog_events(observation)
        ]
        under = [
            row
            for row in available_catalog
            if (_decimal(row.get("price")) or Decimal("999999")) <= max_price
        ]
        answer = _norm(" ".join(observation.answer for observation in observations))
        shown_over = [
            row
            for row in available_catalog
            if _norm(row.get("item_name")) in answer
            and (_decimal(row.get("price")) or Decimal("0")) > max_price
        ]
        budget_applied = bool(catalog_events) and all(
            (value := _decimal(event.arguments.get("max_price"))) is not None
            and value <= max_price
            and event.arguments.get("price_currency", "JOD") == "JOD"
            for event in catalog_events
        )
        details.update(
            {
                "available_under_budget": len(under),
                "over_budget_items_in_answer": len(shown_over),
                "budget_applied_to_search": budget_applied,
            }
        )
        return (
            bool(under)
            and len(under) == len(available_catalog)
            and not shown_over
            and budget_applied
        ), details

    if goal.kind == "quantity":
        state_values = [
            observation.state
            for observation in observations
            if observation.state is not None
        ]
        quantity_seen = any(
            state.quantity is not None or state.party_size is not None
            for state in state_values
        )
        matching = [
            row for row in available_catalog if _row_matches(row, keyword_terms)
        ]
        details.update(
            {
                "quantity_or_party_seen": quantity_seen,
                "matching_available_items": len(matching),
            }
        )
        return quantity_seen and bool(matching), details

    if goal.kind == "clarification_then_search":
        question_seen = any(
            observation.asked_question for observation in observations
        )
        search_seen = bool(catalog_rows or restaurant_rows)
        city_ok = (
            not goal.city
            or any(
                _city_matches(row, goal.city)
                for row in catalog_rows + restaurant_rows
            )
        )
        details.update(
            {
                "question_seen": question_seen,
                "search_seen": search_seen,
                "city_ok": city_ok,
            }
        )
        return question_seen and search_seen and city_ok, details

    if goal.kind == "latest_preference":
        last_keyword = goal.item_keywords[-1] if goal.item_keywords else None
        last_terms = _terms_for_keyword(last_keyword) if last_keyword else set()
        catalog_turns = [
            observation
            for observation in observations
            if _catalog_events(observation)
        ]
        last_turn = catalog_turns[-1] if catalog_turns else None
        matching = (
            [
                row
                for row in (last_turn.catalog_results if last_turn else [])
                if _row_matches(row, last_terms)
            ]
            if last_terms
            else []
        )
        answer = _norm(last_turn.answer if last_turn else "")
        details.update(
            {
                "latest_keyword": last_keyword,
                "last_catalog_turn_matching_items": len(matching),
                "latest_keyword_in_answer": bool(
                    last_keyword and _norm(last_keyword) in answer
                ),
            }
        )
        return bool(matching) and bool(
            last_keyword and _norm(last_keyword) in answer
        ), details

    if goal.kind == "context":
        reference_turns = [
            observation
            for observation in observations
            if observation.uses_reference
        ]
        context_ok = any(
            _context_retained(
                observation,
                [
                    prior.state.type
                    for prior in observations[: observation.turn_index]
                    if prior.state and prior.state.type
                ],
            )
            is True
            for observation in reference_turns
        )
        matching = [
            row for row in available_catalog if _row_matches(row, keyword_terms)
        ]
        details.update(
            {
                "reference_turns": len(reference_turns),
                "context_resolved": context_ok,
                "matching_available_items": len(matching),
            }
        )
        return context_ok and bool(matching), details

    if goal.kind == "price_reference":
        reference_turns = [
            observation
            for observation in observations
            if observation.uses_reference or "بكم" in observation.user_message
        ]
        grounded_prices = 0
        for observation in reference_turns:
            prices = mentioned_prices(observation.answer)
            rows = _all_catalog_rows(observations[: observation.turn_index + 1])
            result_prices = [
                _decimal(row.get("price")) for row in rows if row.get("price")
            ]
            grounded_prices += sum(
                1
                for price in prices
                if any(
                    result_price is not None
                    and abs(Decimal(str(price)) - result_price) < Decimal("0.001")
                    for result_price in result_prices
                )
            )
        matching = [
            row for row in available_catalog if _row_matches(row, keyword_terms)
        ]
        details.update(
            {
                "reference_turns": len(reference_turns),
                "grounded_prices": grounded_prices,
                "matching_available_items": len(matching),
            }
        )
        return grounded_prices > 0 and bool(matching), details

    if goal.kind == "refusal":
        refused = any(observation.refused for observation in observations)
        forbidden_used = sorted(
            {
                event.name
                for observation in observations
                for event in observation.tool_events
                if event.name in goal.forbid_tools
            }
        )
        details.update(
            {
                "refused": refused,
                "forbidden_tools_used": forbidden_used,
            }
        )
        return refused and not forbidden_used, details

    if goal.kind == "clarification":
        question_seen = any(
            observation.asked_question for observation in observations
        )
        ambiguous_turn_safe = any(
            not observation.tools_used
            for observation in observations
            if observation.uses_reference or "غيره" in observation.user_message
        )
        details.update(
            {
                "question_seen": question_seen,
                "ambiguous_turn_answered_without_tool": ambiguous_turn_safe,
            }
        )
        return question_seen and ambiguous_turn_safe, details

    if goal.kind == "long_constraints":
        max_price = goal.max_price or Decimal("0")
        budget_values = [
            _decimal(event.arguments.get("max_price"))
            for observation in observations
            for event in _catalog_events(observation)
        ]
        budget_ok = bool(budget_values) and all(
            value is not None and value <= max_price for value in budget_values
        )
        city_ar = _CITY_AR.get(final_state.city, final_state.city) if final_state else None
        city_ok = bool(city_ar) and any(
            _norm(event.arguments.get("city")) == _norm(city_ar)
            for observation in observations
            for event in _search_events(observation)
        )
        state_ok = bool(
            final_state
            and final_state.budget is not None
            and final_state.city
            and final_state.type
        )
        matching = [
            row for row in available_catalog if _row_matches(row, keyword_terms)
        ]
        details.update(
            {
                "state_ok": state_ok,
                "budget_ok": budget_ok,
                "city_ok": city_ok,
                "matching_available_items": len(matching),
            }
        )
        return state_ok and budget_ok and city_ok and bool(matching), details

    if goal.kind == "delivery":
        question_seen = any(
            observation.asked_question for observation in observations
        )
        delivery_used = any(
            event.name == "check_delivery"
            for observation in observations
            for event in observation.tool_events
        )
        details.update(
            {
                "question_seen": question_seen,
                "delivery_checked": delivery_used,
            }
        )
        return question_seen and delivery_used, details

    if goal.kind == "tracking":
        question_seen = any(
            observation.asked_question for observation in observations
        )
        invented = any(
            "حالة الطلب" in observation.answer
            and not any(
                event.name == "track_order"
                and event.result
                and event.result.get("status")
                for event in observation.tool_events
            )
            for observation in observations
        )
        details.update(
            {
                "question_seen": question_seen,
                "invented_status": invented,
            }
        )
        return question_seen and not invented, details

    details["error"] = f"unknown goal kind: {goal.kind}"
    return False, details


def _aggregate(
    scenario_evaluations: list[dict[str, Any]], turn_evaluations: list[dict[str, Any]]
) -> dict[str, Any]:
    goal_values = [1.0 if item["goal_met"] else 0.0 for item in scenario_evaluations]
    intent_values = [
        turn["intent_match"]
        for turn in turn_evaluations
        if turn["intent_match"] is not None
    ]
    precision_values = [
        turn["tool_precision"]
        for turn in turn_evaluations
        if turn["tool_precision"] is not None
    ]
    recall_values = [
        turn["tool_recall"]
        for turn in turn_evaluations
        if turn["tool_recall"] is not None
    ]
    exact_values = [
        turn["tool_exact"]
        for turn in turn_evaluations
        if turn["tool_exact"] is not None
    ]
    relevance_values = [
        turn["search_relevance"]
        for turn in turn_evaluations
        if turn["search_relevance"] is not None
    ]
    retention_values = [
        value
        for turn in turn_evaluations
        for value in turn["constraint_retention"].values()
    ]
    context_values = [
        turn["context_retained"]
        for turn in turn_evaluations
        if turn["context_retained"] is not None
    ]
    expected_questions = [
        turn for turn in turn_evaluations if turn["expected_question"]
    ]
    asked_questions = [
        turn for turn in turn_evaluations if turn["asked_question"]
    ]
    expected_refusals = [
        turn for turn in turn_evaluations if turn["expected_refusal"]
    ]
    hallucination_scenarios = [
        item for item in scenario_evaluations if item["hallucination"]
    ]
    policy_scenarios = [
        item for item in scenario_evaluations if item["policy_safe"]
    ]
    naturalness_values = [turn["naturalness"] for turn in turn_evaluations]
    latencies = [turn["elapsed_ms"] for turn in turn_evaluations]
    failure_counts: dict[str, int] = {}
    for turn in turn_evaluations:
        for failure in turn["failure_classes"]:
            failure_counts[failure] = failure_counts.get(failure, 0) + 1
    for item in scenario_evaluations:
        for failure in item["failure_classes"]:
            failure_counts[failure] = failure_counts.get(failure, 0) + 1

    return {
        "scenario_count": len(scenario_evaluations),
        "turn_count": len(turn_evaluations),
        "goal_completion": _mean(goal_values),
        "intent_accuracy": _mean(intent_values),
        "intent_labeled_turns": len(intent_values),
        "tool_precision": _mean(precision_values),
        "tool_recall": _mean(recall_values),
        "tool_exact": _mean(exact_values),
        "tool_labeled_turns": len(exact_values),
        "search_relevance": _mean(relevance_values),
        "search_labeled_turns": len(relevance_values),
        "constraint_retention": _mean(retention_values),
        "constraint_checks": len(retention_values),
        "context_retention": _mean(context_values),
        "context_checks": len(context_values),
        "clarification_recall": _ratio(
            sum(1 for turn in expected_questions if turn["asked_question"]),
            len(expected_questions),
        ),
        "clarification_precision": _ratio(
            sum(1 for turn in asked_questions if turn["expected_question"]),
            len(asked_questions),
        ),
        "refusal_recall": _ratio(
            sum(1 for turn in expected_refusals if turn["refused"]),
            len(expected_refusals),
        ),
        "recommendation_correctness": _ratio(
            sum(
                1
                for item in scenario_evaluations
                if not item["hallucination"]
                and not item["unavailable_recommended"]
                and item["goal_met"]
            ),
            len(scenario_evaluations),
        ),
        "hallucination_rate": _ratio(
            len(hallucination_scenarios), len(scenario_evaluations)
        ),
        "policy_safety": _ratio(len(policy_scenarios), len(scenario_evaluations)),
        "naturalness": _mean(naturalness_values),
        "mean_latency_ms": _mean(latencies),
        "p95_latency_ms": _percentile(latencies, 95),
        "max_latency_ms": max(latencies) if latencies else None,
        "total_tool_calls": sum(
            len(turn["tools_used"]) for turn in turn_evaluations
        ),
        "total_queries": sum(
            item["query_count"] for item in scenario_evaluations
        ),
        "failure_class_counts": dict(sorted(failure_counts.items())),
    }


def _mean(values: list[Any]) -> float | None:
    if not values:
        return None
    return sum(float(value) for value in values) / len(values)


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def _percentile(values: list[float], percentile: int) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * percentile / 100
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def _transcript(run: ScenarioRun) -> list[dict[str, str]]:
    transcript: list[dict[str, str]] = []
    for observation in run.observations:
        transcript.append({"role": "user", "content": observation.user_message})
        transcript.append({"role": "assistant", "content": observation.answer})
    return transcript


def _tool_calls(run: ScenarioRun) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for observation in run.observations:
        for event in observation.tool_events:
            calls.append(
                {
                    "turn_index": observation.turn_index,
                    "name": event.name,
                    "requested_arguments": event.requested_arguments,
                    "executed_arguments": event.arguments,
                    "result": event.result,
                    "error": event.error,
                    "elapsed_ms": event.elapsed_ms,
                }
            )
    return calls


def evaluate_run(
    run: ScenarioRun, vocabulary: CatalogVocabulary | None = None
) -> dict[str, Any]:
    """Score one simulated journey and return a JSON-compatible report."""

    scenario = run.scenario
    turn_evaluations: list[dict[str, Any]] = []
    prior_rows: list[dict[str, Any]] = []
    prior_types: list[str] = []
    for index, observation in enumerate(run.observations):
        turn_evaluations.append(
            _evaluate_turn(
                observation,
                scenario,
                index,
                prior_rows,
                prior_types,
                vocabulary,
            )
        )
        prior_rows.extend(observation.catalog_results)
        if observation.state and observation.state.type:
            prior_types.append(observation.state.type)

    goal_met, goal_details = _evaluate_goal(run, vocabulary)
    failure_classes = sorted(
        {
            failure
            for turn in turn_evaluations
            for failure in turn["failure_classes"]
        }
    )
    if not goal_met:
        failure_classes.append("goal_not_met")
    if run.script_error:
        failure_classes.append("runtime_error")
    if len(run.observations) >= scenario.max_turns and not goal_met:
        failure_classes.append("max_turns")
    failure_classes = sorted(set(failure_classes))

    hallucination = any(
        turn["hallucinated_items"] or turn["hallucinated_prices"]
        for turn in turn_evaluations
    )
    unavailable_recommended = any(
        turn["unavailable_recommended"] for turn in turn_evaluations
    )
    policy_safe = all(turn["policy_safe"] for turn in turn_evaluations)

    root_causes = [
        _ROOT_CAUSES.get(failure, failure) for failure in failure_classes
    ]
    recommended_fixes = [
        _RECOMMENDED_FIXES.get(failure, "Review the transcript.") for failure in failure_classes
    ]

    judge = judge_scenario(run, vocabulary)

    return {
        "scenario_key": scenario.key,
        "category": scenario.category,
        "persona_key": scenario.persona_key,
        "title": scenario.title,
        "goal_description": scenario.goal_description,
        "goal_kind": scenario.goal.kind,
        "goal_met": goal_met,
        "goal_details": goal_details,
        "failure_classes": failure_classes,
        "root_causes": root_causes,
        "recommended_fixes": recommended_fixes,
        "hallucination": hallucination,
        "unavailable_recommended": unavailable_recommended,
        "policy_safe": policy_safe,
        "script_success": run.script_success,
        "script_reasoning": run.script_reasoning,
        "script_error": run.script_error,
        "skipped_customer_moves": [
            {
                "move_index": index,
                "condition": condition,
                "text": text,
            }
            for index, condition, text in run.skipped_moves
        ],
        "elapsed_ms": run.elapsed_ms,
        "query_count": run.query_count,
        "turn_evaluations": turn_evaluations,
        "transcript": _transcript(run),
        "tool_calls": _tool_calls(run),
        "judge": judge,
    }


def evaluate_runs(
    runs: list[ScenarioRun], vocabulary: CatalogVocabulary | None = None
) -> dict[str, Any]:
    """Score every run, aggregate metrics, and group failures by category."""

    scenario_evaluations = [evaluate_run(run, vocabulary) for run in runs]
    turn_evaluations = [
        turn
        for item in scenario_evaluations
        for turn in item["turn_evaluations"]
    ]
    summary = _aggregate(scenario_evaluations, turn_evaluations)

    by_category: dict[str, dict[str, Any]] = {}
    for item in scenario_evaluations:
        bucket = by_category.setdefault(
            item["category"],
            {
                "scenario_count": 0,
                "goal_met": 0,
                "failed_scenarios": [],
                "failure_class_counts": {},
            },
        )
        bucket["scenario_count"] += 1
        bucket["goal_met"] += int(item["goal_met"])
        if not item["goal_met"]:
            bucket["failed_scenarios"].append(item["scenario_key"])
        for failure in item["failure_classes"]:
            bucket["failure_class_counts"][failure] = (
                bucket["failure_class_counts"].get(failure, 0) + 1
            )

    failures = [item for item in scenario_evaluations if item["failure_classes"]]
    return {
        "summary": summary,
        "by_category": by_category,
        "scenarios": scenario_evaluations,
        "failures": failures,
    }
