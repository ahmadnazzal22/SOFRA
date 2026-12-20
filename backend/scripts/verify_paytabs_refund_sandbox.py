"""Opt-in PayTabs *sandbox* refund verification harness.

This is the only tool in the refund work that talks to PayTabs. It exists
because a scripted provider cannot prove the real contract: that a refund
request is accepted, that the provider echoes ``cart_id``, that ``tran_ref``
differs from the sale reference, and that a query round-trip reports the same
binding and a definitive status.

It is deliberately conservative:

* it refuses to run unless ``PAYTABS_ENABLED`` is truthy, both
  ``PAYTABS_PROFILE_ID`` and ``PAYTABS_SERVER_KEY`` are present,
  ``PAYTABS_MODE`` is literally ``sandbox``, and ``--confirm-sandbox`` is passed
  (or ``SOFRA_PAYTABS_SANDBOX_CONFIRMED=1``);
* it refuses outright in a production environment and refuses an amount above a
  small sandbox ceiling, so a misconfigured shell cannot move real money;
* it never prints the server key or the profile id, only their presence;
* it performs *only* refund create + refund query — it never captures a
  payment, refunds a real card, or touches a production profile;
* it does not write to any database.

``PAYTABS_MODE=sandbox`` is an explicit, checked declaration rather than a
comment: PayTabs serves practice and live profiles from the same hosts, so the
host alone cannot prove which kind of profile a server key belongs to.

Prerequisites (owner action, outside this repo):

1. A PayTabs **Practice / sandbox** profile, not a live one.
2. A sandbox sale transaction reference (``tran_ref``) created with a PayTabs
   test card through the hosted payment page. That step needs a browser, so it
   is intentionally not automated here.
3. ``PAYTABS_ENABLED=true``, ``PAYTABS_PROFILE_ID``, ``PAYTABS_SERVER_KEY`` and
   ``PAYTABS_REGION`` exported in the shell that runs this tool.

Usage::

    python scripts/verify_paytabs_refund_sandbox.py --check
    python scripts/verify_paytabs_refund_sandbox.py --confirm-sandbox \
        --sale-reference <sandbox sale tran_ref> --amount 1.000 --currency JOD
    python scripts/verify_paytabs_refund_sandbox.py --self-test

Exit codes: ``0`` every check passed, ``1`` a check failed, ``2`` not configured
or refused to run.

What this proves and what it does not: a passing run proves the PayTabs refund
contract for *one* sale reference. It does not prove SOFRA's journal, which is
covered by the local service tests, and it does not enable production.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

if __package__ in (None, ""):  # allow ``python scripts/verify_..._sandbox.py``
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.money import MoneyError, quantize_money  # noqa: E402
from app.services.payments import (  # noqa: E402
    PaymentProviderNotConfigured,
    ProviderRefund,
    _paytabs_configured,
    get_payment_provider,
)

REQUIRED_VARIABLES = (
    "PAYTABS_ENABLED",
    "PAYTABS_PROFILE_ID",
    "PAYTABS_SERVER_KEY",
    "PAYTABS_REGION",
    "PAYTABS_MODE",
)

# PayTabs normalises every refund answer to one of these.
DEFINITIVE_STATUSES = {"succeeded", "failed"}

REQUIRED_MODE = "sandbox"
# A practice refund never needs to be large; the ceiling bounds the damage if a
# live profile is ever presented as a sandbox one.
SANDBOX_MAX_AMOUNT = Decimal("5.000")
BLOCKED_ENVIRONMENTS = {"production", "prod"}


@dataclass
class Check:
    name: str
    passed: bool
    detail: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "passed": self.passed, "detail": self.detail}


def _presence() -> dict[str, str]:
    """Report configuration *presence* only; values never leave this function."""
    report: dict[str, str] = {}
    for name in REQUIRED_VARIABLES:
        value = os.getenv(name)
        report[name] = "set" if value else "missing"
    return report


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Only report readiness.")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Exercise the harness against a local stub (no network).",
    )
    parser.add_argument(
        "--confirm-sandbox",
        action="store_true",
        help="Confirm the configured profile is a PayTabs sandbox/practice profile.",
    )
    parser.add_argument(
        "--sale-reference",
        default=os.getenv("PAYTABS_SANDBOX_SALE_REFERENCE", ""),
        help="Sandbox sale tran_ref the refund is issued against.",
    )
    parser.add_argument("--amount", default="1.000", help="Refund amount (3 dp).")
    parser.add_argument("--currency", default="JOD", help="Refund currency.")
    parser.add_argument(
        "--reason", default="sandbox refund verification", help="Refund reason."
    )
    parser.add_argument("--output", default=None, help="Write the JSON result here.")
    return parser.parse_args(argv)


def _probe(
    provider: Any, *, sale_reference: str, amount: Decimal, currency: str, reason: str
) -> dict[str, Any]:
    """Create one refund and query it back, asserting the binding both times."""
    cart_id = str(uuid.uuid4())
    checks: list[Check] = []
    created: ProviderRefund = provider.refund_intent(
        provider_reference=sale_reference,
        amount=amount,
        currency=currency,
        reason=reason,
        cart_id=cart_id,
    )
    checks.append(
        Check(
            "create_returns_reference",
            bool(created.provider_reference),
            "refund tran_ref present" if created.provider_reference else "empty",
        )
    )
    checks.append(
        Check(
            "create_reference_differs_from_sale",
            created.provider_reference != sale_reference,
            "distinct from the sale reference",
        )
    )
    checks.append(
        Check(
            "create_echoes_cart_id",
            created.cart_id == cart_id,
            "cart_id matches" if created.cart_id == cart_id else "cart_id mismatch",
        )
    )
    checks.append(
        Check(
            "create_amount_matches",
            created.amount is not None and quantize_money(created.amount) == amount,
            f"requested {amount}",
        )
    )
    checks.append(
        Check(
            "create_currency_matches",
            created.currency.upper() == currency.upper() if created.currency else False,
            f"requested {currency}",
        )
    )
    checks.append(
        Check(
            "create_status_known",
            created.status in {"succeeded", "pending", "failed"},
            f"status={created.status}",
        )
    )

    queried: ProviderRefund | None = None
    if created.provider_reference:
        queried = provider.get_refund(created.provider_reference)
        checks.append(
            Check(
                "query_returns_same_reference",
                queried.provider_reference == created.provider_reference,
                "reference stable across query",
            )
        )
        checks.append(
            Check(
                "query_echoes_cart_id",
                queried.cart_id == cart_id,
                "cart_id stable across query",
            )
        )
        checks.append(
            Check(
                "query_status_known",
                queried.status in {"succeeded", "pending", "failed"},
                f"status={queried.status}",
            )
        )
        checks.append(
            Check(
                "query_status_definitive",
                queried.status in DEFINITIVE_STATUSES,
                f"status={queried.status}",
            )
        )

    return {
        "sale_reference": sale_reference,
        "refund_reference": created.provider_reference,
        "cart_id": cart_id,
        "requested_amount": str(amount),
        "requested_currency": currency,
        "create_status": created.status,
        "query_status": queried.status if queried is not None else None,
        "checks": [check.as_dict() for check in checks],
        "passed": all(check.passed for check in checks),
    }


class _SelfTestProvider:
    """Local stub used only to prove the harness orchestration works."""

    provider_code = "paytabs"

    def refund_intent(
        self, *, provider_reference: str, amount: Decimal, currency: str,
        reason: str = "", cart_id: str = "",
    ) -> ProviderRefund:
        self._reference = f"stub-refund-{uuid.uuid4().hex[:8]}"
        self._amount = amount
        self._currency = currency
        self._cart_id = cart_id
        self._sale = provider_reference
        return ProviderRefund(
            provider_reference=self._reference,
            status="succeeded",
            amount=amount,
            currency=currency,
            original_reference=provider_reference,
            cart_id=cart_id,
        )

    def get_refund(self, provider_reference: str) -> ProviderRefund:
        return ProviderRefund(
            provider_reference=provider_reference,
            status="succeeded",
            amount=self._amount,
            currency=self._currency,
            original_reference=self._sale,
            cart_id=self._cart_id,
        )


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    presence = _presence()

    if args.check:
        print(json.dumps({"variables": presence}, indent=2))
        return 0 if set(presence.values()) == {"set"} else 2

    if args.self_test:
        result = _probe(
            _SelfTestProvider(),
            sale_reference="stub-sale",
            amount=quantize_money(Decimal(args.amount)),
            currency=args.currency,
            reason=args.reason,
        )
        print(json.dumps(result, indent=2))
        return 0 if result["passed"] else 1

    confirmed = args.confirm_sandbox or os.getenv(
        "SOFRA_PAYTABS_SANDBOX_CONFIRMED", ""
    ).lower() in {"1", "true", "yes", "on"}
    missing = [name for name, state in presence.items() if state != "set"]
    if missing:
        print(
            "Not configured. Missing variables: "
            + ", ".join(sorted(missing))
            + "\nRun --check to confirm, then export the PayTabs *practice* "
            "profile values and retry.",
            file=sys.stderr,
        )
        return 2
    environment = (os.getenv("SOFRA_ENVIRONMENT") or "").strip().lower()
    if environment in BLOCKED_ENVIRONMENTS:
        print(
            "Refusing to run: SOFRA_ENVIRONMENT is "
            f"'{environment}'. This harness is sandbox-only.",
            file=sys.stderr,
        )
        return 2
    mode = (os.getenv("PAYTABS_MODE") or "").strip().lower()
    if mode != REQUIRED_MODE:
        print(
            "Refusing to run: PAYTABS_MODE must be literally 'sandbox'. "
            f"Got '{mode or 'unset'}'.",
            file=sys.stderr,
        )
        return 2
    try:
        requested_amount = quantize_money(Decimal(args.amount))
    except (ArithmeticError, TypeError, ValueError, MoneyError) as error:
        print(f"Refusing to run: invalid --amount ({error}).", file=sys.stderr)
        return 2
    if requested_amount <= 0 or requested_amount > SANDBOX_MAX_AMOUNT:
        print(
            "Refusing to run: --amount must be between 0.001 and "
            f"{SANDBOX_MAX_AMOUNT:.3f} for a sandbox refund.",
            file=sys.stderr,
        )
        return 2
    currency = args.currency.strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        print(
            "Refusing to run: --currency must be a three-letter ISO code.",
            file=sys.stderr,
        )
        return 2
    if not confirmed:
        print(
            "Refusing to run: pass --confirm-sandbox (or set "
            "SOFRA_PAYTABS_SANDBOX_CONFIRMED=1) after confirming the profile is a "
            "PayTabs sandbox/practice profile.",
            file=sys.stderr,
        )
        return 2
    if not args.sale_reference.strip():
        print(
            "Refusing to run: --sale-reference is required. Create a sandbox sale "
            "with a PayTabs test card first.",
            file=sys.stderr,
        )
        return 2

    if not _paytabs_configured():  # pragma: no cover - defensive
        print("PayTabs is not configured; nothing was sent.", file=sys.stderr)
        return 2

    try:
        provider = get_payment_provider()
    except PaymentProviderNotConfigured:
        print("No PayTabs provider is configured; nothing was sent.", file=sys.stderr)
        return 2

    result = _probe(
        provider,
        sale_reference=args.sale_reference.strip(),
        amount=requested_amount,
        currency=currency,
        reason=args.reason,
    )
    payload = {"mode": "sandbox", **result}
    if args.output:
        Path(args.output).write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"result written to {args.output}")
    else:
        print(json.dumps(payload, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
