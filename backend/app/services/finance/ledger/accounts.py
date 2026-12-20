"""Chart of accounts for the ledger kernel.

An account is identified by a namespaced code such as ``psp.clearance`` or
``merchant.payable.M0001``. The kernel validates the shape of a code and the
account's own invariants; it does **not** ship a business chart, because which
accounts exist is an accounting decision made when the financial core is wired
up, not something a library should assume.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator

from app.services.finance.ledger.errors import (
    DuplicateAccount,
    ImmutableRecord,
    InvalidAccountCode,
    UnknownAccount,
)
from app.services.finance.ledger.types import AccountType, EntrySide
from app.services.money import DEFAULT_CURRENCY, require_currency

MAX_ACCOUNT_CODE = 64
MAX_ACCOUNT_NAME = 160

_ACCOUNT_CODE = re.compile(r"^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$")


def validate_account_code(code: str) -> str:
    """Normalise and validate an account code.

    Codes are lower-case, dot/dash/underscore separated segments. This keeps
    account namespaces predictable (``psp.*``, ``merchant.*``, ``platform.*``)
    and prevents free-form text from becoming a ledger account. Input is
    normalised to lower case so ``CASH`` and ``cash`` cannot become two accounts.
    """
    if not isinstance(code, str):
        raise InvalidAccountCode("Account code must be a string.")
    candidate = code.strip().lower()
    if not candidate or len(candidate) > MAX_ACCOUNT_CODE:
        raise InvalidAccountCode(
            f"Account code must be 1-{MAX_ACCOUNT_CODE} characters."
        )
    if not _ACCOUNT_CODE.match(candidate):
        raise InvalidAccountCode(
            f"Account code {candidate!r} must be lower-case segments "
            "separated by '.', '-' or '_'."
        )
    return candidate


class Account:
    """One ledger account: a code, a human name, a type and a currency."""

    __slots__ = ("_code", "_name", "_type", "_currency")

    def __init__(
        self,
        code: str,
        name: str,
        account_type: AccountType,
        currency: str = DEFAULT_CURRENCY,
    ) -> None:
        if not isinstance(account_type, AccountType):
            raise InvalidAccountCode("account_type must be an AccountType.")
        if not isinstance(name, str) or not name.strip():
            raise InvalidAccountCode("Account name must not be blank.")
        if len(name.strip()) > MAX_ACCOUNT_NAME:
            raise InvalidAccountCode(
                f"Account name must be at most {MAX_ACCOUNT_NAME} characters."
            )
        object.__setattr__(self, "_code", validate_account_code(code))
        object.__setattr__(self, "_name", name.strip())
        object.__setattr__(self, "_type", account_type)
        object.__setattr__(self, "_currency", require_currency(currency))

    def __setattr__(self, name: str, value: object) -> None:
        raise ImmutableRecord("Ledger accounts are immutable once created.")

    @property
    def code(self) -> str:
        return self._code

    @property
    def name(self) -> str:
        return self._name

    @property
    def type(self) -> AccountType:
        return self._type

    @property
    def currency(self) -> str:
        return self._currency

    @property
    def normal_side(self) -> EntrySide:
        return self._type.normal_side

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Account):
            return NotImplemented
        return (
            self._code == other._code
            and self._name == other._name
            and self._type is other._type
            and self._currency == other._currency
        )

    def __hash__(self) -> int:
        return hash((self._code, self._name, self._type, self._currency))

    def __repr__(self) -> str:
        return (
            f"Account(code={self._code!r}, type={self._type.value!r}, "
            f"currency={self._currency!r})"
        )


class ChartOfAccounts:
    """An immutable set of accounts, addressable by code.

    ``with_account`` returns a new chart rather than mutating this one, so a
    chart captured by a posted transaction can never shift underneath it.
    """

    __slots__ = ("_accounts",)

    def __init__(self, accounts: Iterable[Account] = ()) -> None:
        table: dict[str, Account] = {}
        for account in accounts:
            if not isinstance(account, Account):
                raise InvalidAccountCode("Chart entries must be Account objects.")
            if account.code in table:
                raise DuplicateAccount(f"Duplicate account code {account.code!r}.")
            table[account.code] = account
        object.__setattr__(self, "_accounts", table)

    def __setattr__(self, name: str, value: object) -> None:
        raise ImmutableRecord("The chart of accounts is immutable.")

    @classmethod
    def empty(cls) -> "ChartOfAccounts":
        return cls()

    @classmethod
    def from_accounts(cls, accounts: Iterable[Account]) -> "ChartOfAccounts":
        return cls(accounts)

    def with_account(self, account: Account) -> "ChartOfAccounts":
        """Return a new chart containing ``account`` (replacing same code)."""
        merged = dict(self._accounts)
        merged[account.code] = account
        return ChartOfAccounts(merged.values())

    def get(self, code: str) -> Account:
        normalised = validate_account_code(code)
        try:
            return self._accounts[normalised]
        except KeyError as exc:
            raise UnknownAccount(normalised) from exc

    def find(self, code: str) -> Account | None:
        """Return the account or ``None``; never raises for a bad code."""
        try:
            normalised = validate_account_code(code)
        except InvalidAccountCode:
            return None
        return self._accounts.get(normalised)

    def __contains__(self, code: object) -> bool:
        return isinstance(code, str) and self.find(code) is not None

    def __iter__(self) -> Iterator[Account]:
        return iter(tuple(self._accounts.values()))

    def __len__(self) -> int:
        return len(self._accounts)

    def codes(self) -> tuple[str, ...]:
        return tuple(sorted(self._accounts))

    def accounts(self) -> tuple[Account, ...]:
        return tuple(sorted(self._accounts.values(), key=lambda item: item.code))

    def __repr__(self) -> str:
        return f"ChartOfAccounts({', '.join(self.codes()) or 'empty'})"
