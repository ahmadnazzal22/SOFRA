from __future__ import annotations

import base64
import binascii
import ipaddress
import os
from dataclasses import dataclass
from pathlib import Path


def _trusted_proxy_ips() -> frozenset[str]:
    """Parse ``AUTH_TRUSTED_PROXY_IPS`` (comma separated, empty by default).

    M2: ``X-Forwarded-For`` is only trusted when the socket peer is listed here.
    Invalid entries are a configuration error, not a silently ignored value.
    """
    raw = os.getenv("AUTH_TRUSTED_PROXY_IPS", "")
    proxies: set[str] = set()
    for candidate in (item.strip() for item in raw.split(",")):
        if not candidate:
            continue
        try:
            proxies.add(str(ipaddress.ip_address(candidate)))
        except ValueError:
            raise RuntimeError(
                "AUTH_TRUSTED_PROXY_IPS must contain IP addresses only."
            ) from None
    return frozenset(proxies)


def _mfa_encryption_key_value() -> str:
    value = os.getenv("AUTH_MFA_ENCRYPTION_KEY", "")
    key_file = os.getenv("AUTH_MFA_ENCRYPTION_KEY_FILE", "")
    if value and key_file:
        raise RuntimeError(
            "Configure the MFA encryption key from exactly one secret source."
        )
    if not key_file:
        return value
    try:
        return Path(key_file).read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        raise RuntimeError("AUTH_MFA_ENCRYPTION_KEY_FILE could not be read.") from None


@dataclass(frozen=True)
class AuthSettings:
    jwt_signing_secret: bytes
    jwt_algorithm: str
    jwt_issuer: str
    jwt_audience: str
    otp_hmac_secret: bytes
    mfa_encryption_key: bytes | None = None
    # M9: the single source of truth for the access-token lifetime. It is
    # deliberately not environment-configurable: the approved policy is a
    # 120-second access token (the API contract also pins ``expires_in=120``).
    access_token_ttl_seconds: int = 120
    # M2: socket peers allowed to supply ``X-Forwarded-For``.
    trusted_proxy_ips: frozenset[str] = frozenset()
    # Web-only Google sign-in. The BFF owns the client secret and the OAuth
    # handshake; FastAPI only needs the public client ID to validate `aud`.
    google_client_id: str | None = None
    # M9: OTP encryption-at-rest key. Encrypts TestOtpCode.code when provided;
    # codes are stored as plaintext when absent (local dev only). Must be a
    # URL-safe base64 encoding of exactly 32 random bytes, independent of the
    # JWT signing secret and OTP HMAC secret.
    otp_encryption_key: bytes | None = None

    @classmethod
    def from_environment(cls) -> AuthSettings:
        jwt_secret = os.getenv("AUTH_JWT_SIGNING_SECRET", "").encode()
        otp_secret = os.getenv("AUTH_OTP_HMAC_SECRET", "").encode()
        algorithm = os.getenv("AUTH_JWT_ALGORITHM", "HS256")
        if len(jwt_secret) < 32:
            raise RuntimeError(
                "AUTH_JWT_SIGNING_SECRET must contain at least 32 bytes."
            )
        if len(otp_secret) < 32:
            raise RuntimeError("AUTH_OTP_HMAC_SECRET must contain at least 32 bytes.")
        if jwt_secret == otp_secret:
            raise RuntimeError("JWT and OTP HMAC secrets must be different.")
        mfa_key_value = _mfa_encryption_key_value()
        if not mfa_key_value:
            raise RuntimeError(
                "AUTH_MFA_ENCRYPTION_KEY must be configured for administrative MFA."
            )
        if any(
            char
            not in ("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_=")
            for char in mfa_key_value
        ):
            raise RuntimeError(
                "AUTH_MFA_ENCRYPTION_KEY must be URL-safe base64 for 32 random bytes."
            )
        try:
            padded_value = mfa_key_value + "=" * (-len(mfa_key_value) % 4)
            mfa_key = base64.b64decode(padded_value, altchars=b"-_", validate=True)
        except (binascii.Error, ValueError):
            raise RuntimeError(
                "AUTH_MFA_ENCRYPTION_KEY must be URL-safe base64 for 32 random bytes."
            ) from None
        if mfa_key is not None and len(mfa_key) != 32:
            raise RuntimeError(
                "AUTH_MFA_ENCRYPTION_KEY must encode exactly 32 random bytes."
            )
        if mfa_key in {jwt_secret, otp_secret}:
            raise RuntimeError(
                "The MFA encryption key must be independent of other auth secrets."
            )
        if algorithm != "HS256":
            raise RuntimeError("Only HS256 is currently supported for JWT signing.")
        # M9: validate the optional OTP encryption-at-rest key.
        otp_enc_key_value = os.getenv("AUTH_OTP_ENCRYPTION_KEY", "").strip()
        otp_enc_key: bytes | None = None
        if otp_enc_key_value:
            if any(
                char
                not in ("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_=")
                for char in otp_enc_key_value
            ):
                raise RuntimeError(
                    "AUTH_OTP_ENCRYPTION_KEY must be URL-safe base64 for 32 random bytes."
                )
            try:
                padded_value = otp_enc_key_value + "=" * (-len(otp_enc_key_value) % 4)
                otp_enc_key = base64.b64decode(padded_value, altchars=b"-_", validate=True)
            except (binascii.Error, ValueError):
                raise RuntimeError(
                    "AUTH_OTP_ENCRYPTION_KEY must be URL-safe base64 for 32 random bytes."
                ) from None
            if otp_enc_key is not None and len(otp_enc_key) != 32:
                raise RuntimeError(
                    "AUTH_OTP_ENCRYPTION_KEY must encode exactly 32 random bytes."
                )
            if otp_enc_key in {jwt_secret, otp_secret, mfa_key or b""}:
                raise RuntimeError(
                    "The OTP encryption key must be independent of other auth secrets."
                )
        return cls(
            jwt_signing_secret=jwt_secret,
            jwt_algorithm=algorithm,
            jwt_issuer=os.getenv("AUTH_JWT_ISSUER", "sofra"),
            jwt_audience=os.getenv("AUTH_JWT_AUDIENCE", "sofra-api"),
            otp_hmac_secret=otp_secret,
            mfa_encryption_key=mfa_key,
            otp_encryption_key=otp_enc_key,
            trusted_proxy_ips=_trusted_proxy_ips(),
            google_client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip() or None,
        )
