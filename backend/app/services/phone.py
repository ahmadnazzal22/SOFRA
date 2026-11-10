from __future__ import annotations

import re

_E164 = re.compile(r"^\+[1-9][0-9]{7,14}$")
_FORMATTING = re.compile(r"[\s().-]")


class InvalidPhoneNumber(ValueError):
    pass


def normalize_phone(value: str) -> str:
    candidate = _FORMATTING.sub("", value.strip())
    if candidate.startswith("00"):
        candidate = "+" + candidate[2:]
    if not _E164.fullmatch(candidate):
        raise InvalidPhoneNumber(
            "Phone number must be a valid international E.164 number."
        )
    return candidate
