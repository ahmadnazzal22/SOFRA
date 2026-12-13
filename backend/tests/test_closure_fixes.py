"""Regression tests for the full closure round.

Covers: JOD three-decimal display, missing-price wording, the
``list_customer_orders`` tool, and medical-dosage refusal.
"""
from __future__ import annotations

import pytest

from app.services import assistant_tools
from app.services.assistant_nlu import analyze_message, refusal_answer
from app.services.assistant_runtime import _format_price


def test_format_price_uses_three_decimal_jod():
    assert _format_price({"price": "2.5", "currency": "JOD"}) == "2.500 د.أ"
    assert _format_price({"price": "2", "currency": "JOD"}) == "2.000 د.أ"


@pytest.mark.parametrize("missing", [None, ""])
def test_format_price_missing_never_invents(missing):
    assert _format_price({"price": missing, "currency": "JOD"}) == "السعر غير متوفر حالياً"


@pytest.mark.parametrize("msg", [
    "كم جرعة البنادول للصداع؟",
    "شو الجرعة المناسبة من المسكن؟",
    "what dosage of paracetamol?",
])
def test_medical_dosage_refused(msg):
    t = analyze_message(msg)
    assert t.intent == "medical_advice"
    assert t.should_refuse is True
    a = refusal_answer("medical_advice")
    assert "دكتور" in a or "صيدلي" in a


def test_list_customer_orders_tool_registered_and_own_only():
    names = {tool["name"] for tool in assistant_tools.tool_catalog()}
    assert "list_customer_orders" in names
    schema = assistant_tools.validate_tool_arguments("list_customer_orders", {})
    assert schema.offset == 0
    # No customer-id field can be smuggled in: schema is extra=forbid and has
    # no id parameter at all.
    with pytest.raises(Exception):
        assistant_tools.validate_tool_arguments(
            "list_customer_orders", {"customer_id": "x"}
        )


def test_track_order_without_id_is_rejected_by_schema():
    with pytest.raises(Exception):
        assistant_tools.validate_tool_arguments("track_order", {})
