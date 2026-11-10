from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class AuthSettings:
    jwt_signing_secret: bytes
    jwt_algorithm: str
    jwt_issuer: str
    jwt_audience: str
    otp_hmac_secret: bytes
    access_token_ttl_seconds: int = 120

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
        if algorithm != "HS256":
            raise RuntimeError("Only HS256 is currently supported for JWT signing.")
        return cls(
            jwt_signing_secret=jwt_secret,
            jwt_algorithm=algorithm,
            jwt_issuer=os.getenv("AUTH_JWT_ISSUER", "sofra"),
            jwt_audience=os.getenv("AUTH_JWT_AUDIENCE", "sofra-api"),
            otp_hmac_secret=otp_secret,
        )
