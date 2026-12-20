"""Explicit finance policy objects and the documented account template.

Nothing here sets a commission rate, refund policy, discount bearer or COD
variance treatment. Those are business decisions and must be supplied by an
authorized caller for every operation.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.services.money import decimal_value, quantize_money


class FinanceError(Exception):
    """Base class for finance-domain failures (mapped to HTTP by the API)."""


class PolicyRequired(FinanceError):
    """A business policy is missing; the operation fails closed."""


class NotFound(FinanceError):
    """Referenced entity does not exist."""


class Conflict(FinanceError):
    """Duplicate write or state conflict."""


class InvalidState(FinanceError):
    """Operation is not valid for the current state."""


class AuthorizationError(FinanceError):
    """Caller is not allowed to access this financial record."""


COD_VARIANCE_POLICIES = frozenset({"post_on_approval", "investigate_only"})


def validate_cod_variance_policy(value: str | None) -> str:
    """Validate the stored COD variance policy without inventing a default."""
    if value not in COD_VARIANCE_POLICIES:
        raise PolicyRequired(
            "COD variance policy must be post_on_approval or investigate_only."
        )
    return value


# Account template. Seeded only by explicit admin action after accountant review.
# Codes follow the ledger kernel's lowercase dotted-code rules.
ACCOUNT_TEMPLATE: tuple[tuple[str, str, str], ...] = (
    ("cash.korsera", "KORSERA bank/cash", "asset"),
    ("cash.psp", "Payment processor balance", "asset"),
    ("cash.courier", "Cash held by couriers", "asset"),
    ("clearing.psp", "Payment processor clearing", "asset"),
    ("liability.customer_advance", "Customer prepayment / advance", "liability"),
    ("receivable.customer", "Customer receivable", "asset"),
    ("liability.restaurant_payable", "Restaurant payable", "liability"),
    ("liability.courier_payable", "Courier payable", "liability"),
    ("liability.gateway_fees", "Processor fees payable", "liability"),
    ("revenue.commission", "Platform commission revenue", "revenue"),
    ("revenue.delivery", "Delivery service revenue", "revenue"),
    ("revenue.service_fee", "Service fee revenue", "revenue"),
    ("revenue.cod_variance", "COD overage revenue", "revenue"),
    ("revenue.other", "Other revenue", "revenue"),
    ("expense.discount", "Discount expense", "expense"),
    ("expense.delivery", "Delivery cost", "expense"),
    ("expense.cod_shortage", "COD shortage expense", "expense"),
    ("expense.gateway_fees", "Processor fees", "expense"),
    ("expense.salaries", "Salaries and rewards", "expense"),
    ("expense.marketing", "Marketing and advertising", "expense"),
    ("expense.subscriptions", "Subscriptions and services", "expense"),
    ("expense.operating", "Other operating expense", "expense"),
)

CATEGORY_ACCOUNTS: dict[str, str] = {
    "salaries": "expense.salaries",
    "marketing": "expense.marketing",
    "subscriptions": "expense.subscriptions",
    "operating": "expense.operating",
    "gateway_fees": "expense.gateway_fees",
    "other": "revenue.other",
    "commission": "revenue.commission",
    "delivery": "revenue.delivery",
    "service_fee": "revenue.service_fee",
}


@dataclass(frozen=True, slots=True)
class CommissionPolicy:
    """Rate supplied by an authorized admin; never a library default."""

    basis: str
    rate: Decimal
    note: str

    def __post_init__(self) -> None:
        if self.basis not in {"order_total", "item_subtotal"}:
            raise PolicyRequired(
                "Commission basis must be order_total or item_subtotal."
            )
        rate = decimal_value(self.rate, label="commission rate")
        if not (Decimal(0) <= rate <= Decimal(1)):
            raise PolicyRequired("Commission rate must be between 0 and 1.")
        object.__setattr__(self, "rate", rate)

    def apply(self, amount: Decimal, currency: str = "JOD") -> Decimal:
        if self.basis != "order_total":
            raise PolicyRequired(
                "item_subtotal basis requires an explicit gross amount."
            )
        return quantize_money(amount * self.rate, currency)


@dataclass(frozen=True, slots=True)
class CourierSplit:
    """Courier/platform split supplied by an authorized caller."""

    courier_share: Decimal
    incentive: Decimal = Decimal(0)
    deduction: Decimal = Decimal(0)
    currency: str = "JOD"

    def __post_init__(self) -> None:
        for field, label in (
            ("courier_share", "courier_share"),
            ("incentive", "incentive"),
            ("deduction", "deduction"),
        ):
            amount = quantize_money(
                decimal_value(getattr(self, field), label=label), self.currency
            )
            if amount < 0:
                raise PolicyRequired(f"{label} must not be negative.")
            object.__setattr__(self, field, amount)
        if self.currency != "JOD":
            raise PolicyRequired("Only JOD courier earnings are supported.")
