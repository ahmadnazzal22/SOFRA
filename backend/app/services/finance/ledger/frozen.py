"""Helpers that keep ledger records immutable in depth.

Frozen dataclasses stop attribute assignment; these helpers stop mutation of the
``dict``/``list`` values those attributes point at. Without them a caller could
post a transaction and then edit the metadata it was recorded with.
"""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from app.services.finance.ledger.errors import InvalidMetadata

MAX_METADATA_ITEMS = 32
MAX_METADATA_KEY = 64
MAX_METADATA_VALUE = 512


def freeze_metadata(
    value: Mapping[str, str] | None,
    *,
    label: str = "metadata",
    max_items: int = MAX_METADATA_ITEMS,
    max_key: int = MAX_METADATA_KEY,
    max_value: int = MAX_METADATA_VALUE,
) -> Mapping[str, str]:
    """Return a read-only, size-bounded copy of a flat string mapping."""
    if value is None:
        return MappingProxyType({})
    if not isinstance(value, Mapping):
        raise InvalidMetadata(f"{label} must be a mapping of strings.")
    if len(value) > max_items:
        raise InvalidMetadata(f"{label} may contain at most {max_items} entries.")
    frozen: dict[str, str] = {}
    for raw_key, raw_value in value.items():
        if not isinstance(raw_key, str) or not isinstance(raw_value, str):
            raise InvalidMetadata(f"{label} keys and values must be strings.")
        key = raw_key.strip()
        if not key:
            raise InvalidMetadata(f"{label} keys must not be blank.")
        if len(key) > max_key:
            raise InvalidMetadata(f"{label} keys must be at most {max_key} chars.")
        if len(raw_value) > max_value:
            raise InvalidMetadata(
                f"{label}[{key!r}] must be at most {max_value} chars."
            )
        frozen[key] = raw_value
    return MappingProxyType(frozen)


def freeze_tuple(value: Any, *, label: str) -> tuple[Any, ...]:
    """Copy any finite iterable into a tuple, rejecting non-iterables."""
    if isinstance(value, (str, bytes)):
        raise InvalidMetadata(f"{label} must be a sequence, not a string.")
    try:
        return tuple(value)
    except TypeError as exc:  # pragma: no cover - defensive
        raise InvalidMetadata(f"{label} must be a sequence.") from exc
