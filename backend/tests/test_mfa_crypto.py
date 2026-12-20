from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from app.services.mfa import (
    MfaCryptoError,
    decrypt_totp_secret,
    encrypt_totp_secret,
    generate_totp_secret,
    provisioning_uri,
    totp_code,
    verify_totp,
)


def test_totp_matches_rfc_6238_sha1_vector() -> None:
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
    assert totp_code(secret, timestamp=59) == "287082"


def test_totp_verifies_with_window_and_rejects_reuse() -> None:
    secret = generate_totp_secret()
    instant = 1_700_000_000
    code = totp_code(secret, timestamp=instant)
    counter = verify_totp(secret, code, timestamp=instant)
    assert counter is not None
    assert verify_totp(secret, code, timestamp=instant, last_counter=counter) is None
    assert verify_totp(secret, "00000", timestamp=instant) is None


def test_totp_accepts_adjacent_time_step_only_within_the_window() -> None:
    secret = generate_totp_secret()
    instant = 1_700_000_000
    adjacent_code = totp_code(secret, timestamp=instant + 30)
    assert verify_totp(secret, adjacent_code, timestamp=instant) is not None
    assert verify_totp(secret, adjacent_code, timestamp=instant - 90) is None


def test_encrypted_secret_round_trips_and_rejects_wrong_key_or_tampering() -> None:
    secret = generate_totp_secret()
    envelope = encrypt_totp_secret(secret, b"k" * 32)
    assert decrypt_totp_secret(envelope, b"k" * 32) == secret
    with pytest.raises(MfaCryptoError):
        decrypt_totp_secret(envelope, b"x" * 32)
    with pytest.raises(MfaCryptoError):
        encrypt_totp_secret(secret, b"short")
    tampered = envelope[:-1] + bytes([envelope[-1] ^ 1])
    with pytest.raises(MfaCryptoError):
        decrypt_totp_secret(tampered, b"k" * 32)


def test_provisioning_uri_uses_standard_totp_parameters() -> None:
    secret = generate_totp_secret()
    parsed = urlparse(provisioning_uri(secret, "admin@example.test"))
    query = parse_qs(parsed.query)
    assert parsed.scheme == "otpauth"
    assert parsed.netloc == "totp"
    assert query["secret"] == [secret]
    assert query["issuer"] == ["SOFRA"]
    assert query["algorithm"] == ["SHA1"]
    assert query["digits"] == ["6"]
    assert query["period"] == ["30"]
