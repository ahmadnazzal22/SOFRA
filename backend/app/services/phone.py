import re

_E164 = re.compile(r"^\+[1-9][0-9]{7,14}$")
_FORMATTING = re.compile(r"[\s().-]")


class InvalidPhoneNumber(ValueError):
    pass


def normalize_phone(value: str) -> str:
    candidate = _FORMATTING.sub("", value.strip())
    if candidate.startswith("00"):
        candidate = "+" + candidate[2:]
    # Jordan local mobile/landline: 07XXXXXXXX / 06XXXXXXX -> +962...
    if candidate.startswith("0") and len(candidate) in (9, 10):
        candidate = "+962" + candidate[1:]
    if not _E164.fullmatch(candidate):
        raise InvalidPhoneNumber(
            "Phone number must be a valid international E.164 number."
        )
    return candidate
