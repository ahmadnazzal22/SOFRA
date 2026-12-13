from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from typing import Any

from app.core.auth_settings import AuthSettings


class InvalidToken(ValueError):
    pass


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    decoded = base64.b64decode(
        value + "=" * (-len(value) % 4),
        altchars=b"-_",
        validate=True,
    )
    if _b64encode(decoded) != value:
        raise ValueError("Non-canonical base64url value.")
    return decoded


def create_access_token(
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    settings: AuthSettings,
    now: int | None = None,
) -> tuple[str, int]:
    issued_at = int(time.time()) if now is None else now
    expires_at = issued_at + settings.access_token_ttl_seconds
    header = {"alg": settings.jwt_algorithm, "typ": "JWT"}
    claims = {
        "sub": str(user_id),
        "sid": str(session_id),
        "iat": issued_at,
        "exp": expires_at,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    encoded_header = _b64encode(json.dumps(header, separators=(",", ":")).encode())
    encoded_claims = _b64encode(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{encoded_header}.{encoded_claims}"
    signature = hmac.new(
        settings.jwt_signing_secret, signing_input.encode("ascii"), hashlib.sha256
    ).digest()
    return f"{signing_input}.{_b64encode(signature)}", expires_at


def decode_access_token(
    token: str, settings: AuthSettings, now: int | None = None
) -> dict[str, Any]:
    if len(token) > 8192:
        raise InvalidToken("Invalid access token.")
    try:
        header_part, claims_part, signature_part = token.split(".")
        header = json.loads(_b64decode(header_part))
        claims = json.loads(_b64decode(claims_part))
        if not isinstance(header, dict) or not isinstance(claims, dict):
            raise ValueError
        if header.get("alg") != settings.jwt_algorithm or header.get("typ") != "JWT":
            raise ValueError
        signing_input = f"{header_part}.{claims_part}"
        expected = hmac.new(
            settings.jwt_signing_secret, signing_input.encode("ascii"), hashlib.sha256
        ).digest()
        if not hmac.compare_digest(expected, _b64decode(signature_part)):
            raise ValueError
        issued_at = claims["iat"]
        expires_at = claims["exp"]
        instant = int(time.time()) if now is None else now
        if (
            type(issued_at) is not int
            or type(expires_at) is not int
            or expires_at - issued_at != settings.access_token_ttl_seconds
            or issued_at > instant + 30
            or expires_at <= instant
            or claims.get("iss") != settings.jwt_issuer
            or claims.get("aud") != settings.jwt_audience
        ):
            raise ValueError
        uuid.UUID(claims["sub"])
        uuid.UUID(claims["sid"])
        return claims
    except (
        ValueError,
        KeyError,
        TypeError,
        json.JSONDecodeError,
        UnicodeDecodeError,
    ) as exc:
        raise InvalidToken("Invalid access token.") from exc


def create_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
