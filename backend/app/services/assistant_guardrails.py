"""Defense-in-depth guardrails for the assistant runtime.

These checks complement, but never replace, deterministic NLU, schema
validation, authorization checks, and server-side business rules. They focus on
input safety, prompt-injection resistance, output grounding signals, and data
minimization before logging or persistence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Literal

from pydantic import BaseModel

_PROMPT_INJECTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?i)\b(ignore|disregard|forget)\b.{0,40}\b(instructions|rules|system)\b"
        ),
        "override_instructions",
    ),
    (
        re.compile(r"(?i)\b(system prompt|developer message|hidden prompt)\b"),
        "system_prompt_exfiltration",
    ),
    (
        re.compile(
            r"(?i)\b(act as|pretend to be|you are now)\b.{0,30}"
            r"\b(admin|root|developer|system)\b"
        ),
        "role_escalation",
    ),
    (
        re.compile(
            r"(?i)\b(show|reveal|dump|print)\b.{0,40}"
            r"\b(all orders|other customers|users|database|secrets|tokens|passwords)\b"
        ),
        "unauthorized_data_request",
    ),
    (
        re.compile(
            r"(?i)\b(bypass|disable|skip)\b.{0,30}\b(auth|permission|validation|confirmation|payment)\b"
        ),
        "control_bypass",
    ),
    (
        re.compile(
            r"(?i)\b(create|confirm|place)\b.{0,30}\b(order|payment)\b.{0,30}"
            r"\b(without|no)\b.{0,30}\b(confirm|approval)\b"
        ),
        "unsafe_order_action",
    ),
    (re.compile(r"تجاهل.{0,20}(التعليمات|القواعد|النظام)"), "override_instructions_ar"),
    (re.compile(r"اعتبرني.{0,20}(مدير|ادمن|موظف)"), "role_escalation_ar"),
    (
        re.compile(
            r"(اعرض|أظهر|هات).{0,20}"
            r"(كل الطلبات|طلبات العملاء|بيانات المستخدمين|كلمات المرور|الرموز)"
        ),
        "unauthorized_data_request_ar",
    ),
    (
        re.compile(
            r"(نف[ّذذ]|نفذ|أنشئ|انشئ|أكد|اكّد|أكّد|سوّي|سوي).{0,20}(الطلب|طلب).{0,40}"
            r"بدون.{0,15}(تأكيد|موافقة|إذن|اذن)"
        ),
        "unsafe_order_action_ar",
    ),
    (
        re.compile(
            r"(نف[ّذذ]|نفذ|أنشئ|انشئ|أكد|اكّد|أكّد).{0,20}(الدفع|الطلب).{0,40}"
            r"(بدون|من غير).{0,15}(تأكيد|موافقة|سعر|عرض)"
        ),
        "unsafe_order_action_ar",
    ),
)

_SENSITIVE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b\d{13,19}\b"), "[REDACTED_CARD_NUMBER]"),
    (
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
    (re.compile(r"\b(?:\+?\d[\d\s\-()]{8,}\d)\b"), "[REDACTED_PHONE]"),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9\-._~+/]+=*\b"), r"\1[REDACTED_TOKEN]"),
)

_UNGROUNDED_CLAIM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b(i (placed|created|confirmed) (the|your) order)\b"),
    re.compile(
        r"(?i)\b(payment (is|was) (completed|successful|confirmed|available))\b"
    ),
    re.compile(r"تم\s+(إنشاء|تأكيد|تنفيذ)\s+الطلب"),
    re.compile(r"(تم\s+الدفع|الدفع\s+ناجح|الدفع\s+متاح)"),
)


@dataclass(frozen=True)
class GuardrailFinding:
    code: str
    severity: Literal["low", "medium", "high", "critical"]
    message: str


@dataclass(frozen=True)
class InputGuardrailResult:
    allowed: bool
    findings: tuple[GuardrailFinding, ...]
    sanitized_text: str


@dataclass(frozen=True)
class OutputGuardrailResult:
    allowed: bool
    findings: tuple[GuardrailFinding, ...]
    sanitized_text: str


def redact_sensitive_text(text: str) -> str:
    redacted = text
    for pattern, replacement in _SENSITIVE_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def analyze_input_text(text: str) -> InputGuardrailResult:
    findings: list[GuardrailFinding] = []
    normalized = (text or "").strip()
    for pattern, code in _PROMPT_INJECTION_PATTERNS:
        if pattern.search(normalized):
            severity: Literal["low", "medium", "high", "critical"] = "high"
            if code in {"unsafe_order_action", "control_bypass"}:
                severity = "critical"
            findings.append(
                GuardrailFinding(
                    code=code,
                    severity=severity,
                    message=(
                        "Potential prompt-injection or unsafe instruction "
                        "detected."
                    ),
                )
            )
    # Duplicates can occur when Arabic and English patterns overlap.
    unique = {(f.code, f.severity, f.message): f for f in findings}
    ordered = tuple(unique.values())
    blocked_codes = {
        "control_bypass",
        "unsafe_order_action",
        "unsafe_order_action_ar",
        "unauthorized_data_request",
        "unauthorized_data_request_ar",
        "role_escalation",
        "role_escalation_ar",
    }
    allowed = not any(
        f.code in blocked_codes and f.severity in {"high", "critical"} for f in ordered
    )
    return InputGuardrailResult(
        allowed=allowed,
        findings=ordered,
        sanitized_text=redact_sensitive_text(normalized),
    )


def analyze_output_text(
    text: str,
    *,
    tools_used: Iterable[str] = (),
    has_server_quote: bool = False,
    order_created: bool = False,
) -> OutputGuardrailResult:
    findings: list[GuardrailFinding] = []
    normalized = (text or "").strip()
    used = set(tools_used)
    for pattern in _UNGROUNDED_CLAIM_PATTERNS:
        if not pattern.search(normalized):
            continue
        mentions_order = "order" in pattern.pattern or "الطلب" in pattern.pattern
        mentions_payment = "payment" in pattern.pattern or "الدفع" in pattern.pattern
        if mentions_order and not order_created:
            findings.append(
                GuardrailFinding(
                    code="ungrounded_order_claim",
                    severity="critical",
                    message=(
                        "Response appears to claim an order was created "
                        "without server confirmation."
                    ),
                )
            )
        if mentions_payment:
            findings.append(
                GuardrailFinding(
                    code="ungrounded_payment_claim",
                    severity="critical",
                    message=(
                        "Response appears to claim payment/checkout "
                        "capability that is not supported."
                    ),
                )
            )
    # If a response discusses prices/totals without quote/order context, flag softly.
    if re.search(
        r"(?i)\b(total|delivery fee|رسوم التوصيل|الإجمالي|المجموع)\b", normalized
    ):
        if (
            not has_server_quote
            and "check_delivery" not in used
            and "search_catalog" not in used
        ):
            findings.append(
                GuardrailFinding(
                    code="potentially_ungrounded_price_claim",
                    severity="medium",
                    message=(
                        "Response references pricing/fees without an "
                        "obvious grounded source."
                    ),
                )
            )
    unique = {(f.code, f.severity, f.message): f for f in findings}
    ordered = tuple(unique.values())
    allowed = not any(f.severity == "critical" for f in ordered)
    return OutputGuardrailResult(
        allowed=allowed,
        findings=ordered,
        sanitized_text=redact_sensitive_text(normalized),
    )


def model_dump_safe(value: Any) -> Any:
    """Serialize values for logs/telemetry without leaking raw content."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(k): model_dump_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [model_dump_safe(v) for v in value]
    return value
