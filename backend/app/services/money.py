"""Exact money arithmetic for SOFRA pricing.

Rules enforced here (see ``docs/pricing/README.md``):

* money is always :class:`decimal.Decimal`; ``float`` is rejected outright so a
  binary floating-point value can never silently enter a price;
* every currency has an explicit ISO 4217 exponent (JOD = 3);
* amounts are quantised with ``ROUND_HALF_UP`` to the currency's minor unit;
* conversions to/from integer minor units are exact.

Nothing in this module reads configuration or touches a database, which keeps
it usable from pure pricing tests and from request handlers alike.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

#: ISO 4217 minor-unit exponents. Only currencies SOFRA can actually quote in.
CURRENCY_EXPONENTS: dict[str, int] = {"JOD": 3}

DEFAULT_CURRENCY = "JOD"


class MoneyError(ValueError):
    """Raised for an unsupported currency or an unusable money value."""


def require_currency(currency: str) -> str:
    code = (currency or "").strip().upper()
    if code not in CURRENCY_EXPONENTS:
        raise MoneyError(f"Unsupported currency: {currency!r}.")
    return code


def decimal_value(value: Decimal | int | str, *, label: str = "amount") -> Decimal:
    """Convert a supported money input to Decimal, rejecting floats.

    ``bool`` is rejected as well: it is an ``int`` subclass and almost always a
    programming mistake in a price path.
    """
    if isinstance(value, bool):
        raise MoneyError(f"{label} must be a decimal amount, not a boolean.")
    if isinstance(value, float):
        raise MoneyError(
            f"{label} must not be a float; use Decimal for monetary values."
        )
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, int):
        result = Decimal(value)
    elif isinstance(value, str):
        try:
            result = Decimal(value.strip())
        except InvalidOperation as exc:
            raise MoneyError(f"{label} is not a valid decimal amount.") from exc
    else:
        raise MoneyError(f"{label} must be a Decimal, int or numeric string.")
    if not result.is_finite():
        raise MoneyError(f"{label} must be a finite amount.")
    return result


def exponent_for(currency: str) -> int:
    return CURRENCY_EXPONENTS[require_currency(currency)]


def quantum_for(currency: str) -> Decimal:
    return Decimal(1).scaleb(-exponent_for(currency))


def quantize_money(
    value: Decimal | int | str,
    currency: str = DEFAULT_CURRENCY,
    *,
    label: str = "amount",
) -> Decimal:
    """Quantise a value to the currency's minor unit (half-up)."""
    return decimal_value(value, label=label).quantize(
        quantum_for(currency), rounding=ROUND_HALF_UP
    )


def zero_money(currency: str = DEFAULT_CURRENCY) -> Decimal:
    return quantize_money(Decimal(0), currency)


def to_minor_units(value: Decimal | int | str, currency: str = DEFAULT_CURRENCY) -> int:
    """Exact integer minor units; refuses sub-minor-unit precision."""
    amount = decimal_value(value)
    exponent = exponent_for(currency)
    scaled = amount.scaleb(exponent)
    if scaled != scaled.to_integral_value():
        raise MoneyError(
            f"{amount} has more precision than {currency} minor units allow."
        )
    return int(scaled)


def from_minor_units(minor: int, currency: str = DEFAULT_CURRENCY) -> Decimal:
    if isinstance(minor, bool) or not isinstance(minor, int):
        raise MoneyError("Minor units must be an integer.")
    return quantize_money(Decimal(minor).scaleb(-exponent_for(currency)), currency)


def assert_non_negative(value: Decimal, *, label: str = "amount") -> Decimal:
    if value < 0:
        raise MoneyError(f"{label} must not be negative.")
    return value


def clamp_money(
    value: Decimal,
    *,
    minimum: Decimal | None = None,
    maximum: Decimal | None = None,
    currency: str = DEFAULT_CURRENCY,
) -> Decimal:
    """Clamp a quantised amount into an inclusive range."""
    result = quantize_money(value, currency)
    if minimum is not None and result < quantize_money(minimum, currency):
        result = quantize_money(minimum, currency)
    if maximum is not None and result > quantize_money(maximum, currency):
        result = quantize_money(maximum, currency)
    return result
