from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

TOTP_PERIOD_SECONDS = 30
TOTP_DIGITS = 6
TOTP_WINDOW_STEPS = 1
_ENVELOPE_VERSION = b"\x01"
_ENVELOPE_AAD = b"sofra-admin-mfa-v1"


class MfaCryptoError(ValueError):
    pass


def generate_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _decode_secret(secret: str) -> bytes:
    if not secret or any(
        char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567" for char in secret
    ):
        raise ValueError("Invalid TOTP secret.")
    try:
        return base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=False)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid TOTP secret.") from exc


def totp_code(secret: str, *, timestamp: float | None = None) -> str:
    instant = time.time() if timestamp is None else timestamp
    counter = int(instant // TOTP_PERIOD_SECONDS)
    if counter < 0:
        raise ValueError("TOTP timestamp must not be before the Unix epoch.")
    digest = hmac.new(
        _decode_secret(secret), struct.pack(">Q", counter), hashlib.sha1
    ).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{value % (10**TOTP_DIGITS):0{TOTP_DIGITS}d}"


def verify_totp(
    secret: str,
    code: str,
    *,
    timestamp: float | None = None,
    last_counter: int | None = None,
) -> int | None:
    if len(code) != TOTP_DIGITS or not code.isascii() or not code.isdigit():
        return None
    instant = time.time() if timestamp is None else timestamp
    current_counter = int(instant // TOTP_PERIOD_SECONDS)
    for counter in range(
        current_counter - TOTP_WINDOW_STEPS, current_counter + TOTP_WINDOW_STEPS + 1
    ):
        if counter < 0 or (last_counter is not None and counter <= last_counter):
            continue
        candidate = totp_code(secret, timestamp=counter * TOTP_PERIOD_SECONDS)
        if hmac.compare_digest(candidate, code):
            return counter
    return None


def encrypt_totp_secret(secret: str, key: bytes) -> bytes:
    if len(key) != 32:
        raise MfaCryptoError("The MFA encryption key must be exactly 32 bytes.")
    try:
        plaintext = secret.encode("ascii")
    except UnicodeEncodeError as exc:
        raise MfaCryptoError("Invalid TOTP secret.") from exc
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, _ENVELOPE_AAD)
    return _ENVELOPE_VERSION + nonce + ciphertext


def decrypt_totp_secret(envelope: bytes, key: bytes) -> str:
    if len(key) != 32 or len(envelope) < 1 + 12 + 16:
        raise MfaCryptoError("Invalid MFA ciphertext or encryption key.")
    if envelope[:1] != _ENVELOPE_VERSION:
        raise MfaCryptoError("Unsupported MFA ciphertext version.")
    try:
        plaintext = AESGCM(key).decrypt(envelope[1:13], envelope[13:], _ENVELOPE_AAD)
        return plaintext.decode("ascii")
    except (InvalidTag, UnicodeDecodeError, ValueError) as exc:
        raise MfaCryptoError("MFA ciphertext authentication failed.") from exc


def provisioning_uri(secret: str, account_name: str, *, issuer: str = "SOFRA") -> str:
    label = quote(f"{issuer}:{account_name}", safe="")
    query = urlencode(
        {
            "secret": secret,
            "issuer": issuer,
            "algorithm": "SHA1",
            "digits": str(TOTP_DIGITS),
            "period": str(TOTP_PERIOD_SECONDS),
        }
    )
    return f"otpauth://totp/{label}?{query}"
