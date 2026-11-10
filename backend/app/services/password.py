from __future__ import annotations

import os

from argon2 import PasswordHasher, Type, exceptions


def _positive_setting(name: str, default: int, maximum: int) -> int:
    raw = os.getenv(name)
    value = default if raw is None else int(raw)
    if value < 1 or value > maximum:
        raise RuntimeError(f"{name} is outside the supported range.")
    return value


def _hasher() -> PasswordHasher:
    return PasswordHasher(
        time_cost=_positive_setting("AUTH_ARGON2_TIME_COST", 3, 10),
        memory_cost=_positive_setting("AUTH_ARGON2_MEMORY_COST_KIB", 65536, 1048576),
        parallelism=_positive_setting("AUTH_ARGON2_PARALLELISM", 4, 16),
        hash_len=32,
        salt_len=16,
        type=Type.ID,
    )


def hash_password(password: str) -> str:
    if len(password) < 12:
        raise ValueError("Password must be at least 12 characters long.")
    return _hasher().hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher().verify(password_hash, password)
    except (exceptions.VerificationError, exceptions.InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return _hasher().check_needs_rehash(password_hash)
    except exceptions.InvalidHashError:
        return True
