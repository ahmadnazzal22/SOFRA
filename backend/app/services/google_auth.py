"""Verify Google OpenID Connect ID tokens for the web-only sign-in flow.

The Next.js BFF performs the browser redirect and the authorization-code
exchange. FastAPI is the only component allowed to decide whether the resulting
identity is a valid SOFRA account, so it verifies the ID token against Google's
published JWKS, including audience, issuer, expiry, nonce and email
verification.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import jwt

GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "[::1]"})


class GoogleTokenInvalid(ValueError):
    pass


def _local_test_provider() -> tuple[str, tuple[str, ...]] | None:
    """Return the loopback OIDC provider used by credential-free E2E tests.

    The override needs both an explicit opt-in and the isolated test
    environment. A malformed loopback URL is a configuration error: tests must
    fail closed rather than silently fall back to (or contact) Google.
    """
    if os.getenv("SOFRA_GOOGLE_DEV_PROVIDER") != "1":
        return None
    if os.getenv("SOFRA_ENVIRONMENT") != "test":
        return None

    jwks_url = (
        os.getenv("SOFRA_GOOGLE_DEV_JWKS_URL")
        or os.getenv("GOOGLE_OAUTH_JWKS_URL")
        or ""
    ).strip()
    issuer = (
        os.getenv("SOFRA_GOOGLE_DEV_ISSUER")
        or os.getenv("GOOGLE_OAUTH_ISSUER")
        or ""
    ).strip()
    if not jwks_url or not issuer:
        raise GoogleTokenInvalid("Local test identity provider is not configured.")
    parsed = urlsplit(jwks_url)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.hostname.lower() not in _LOOPBACK_HOSTS
    ):
        raise GoogleTokenInvalid("Invalid local test identity provider URL.")
    return jwks_url, (issuer,)


def google_token_provider() -> tuple[str, tuple[str, ...]]:
    """Resolve the JWKS URL and accepted issuers for ID-token verification."""
    return _local_test_provider() or (GOOGLE_JWKS_URL, GOOGLE_ISSUERS)


@dataclass(frozen=True)
class GoogleIdentityClaims:
    subject: str
    email: str


GoogleTokenVerifier = Callable[[str, str, str], GoogleIdentityClaims]


def _signing_key_for_token(id_token: str) -> Any:
    """Return the key object PyJWT should use for ``id_token``.

    Kept as a module function so tests can replace the JWKS lookup without
    network access.
    """
    jwks_url, _ = google_token_provider()
    client = jwt.PyJWKClient(jwks_url, cache_keys=True)
    return client.get_signing_key_from_jwt(id_token)


def verify_google_id_token(
    id_token: str, nonce: str, client_id: str
) -> GoogleIdentityClaims:
    if not client_id:
        raise GoogleTokenInvalid("Google sign-in is not configured.")

    _, issuers = google_token_provider()
    try:
        signing_key = _signing_key_for_token(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=issuers,
            options={
                "require": [
                    "sub",
                    "email",
                    "email_verified",
                    "nonce",
                    "aud",
                    "iss",
                    "exp",
                    "iat",
                ],
                "verify_signature": True,
                "verify_aud": True,
                "verify_iss": True,
                "verify_exp": True,
                "verify_iat": True,
            },
        )
    except Exception as exc:
        # Never expose JWT/JWKS internals to the client or the audit log.
        raise GoogleTokenInvalid("Invalid Google identity token.") from exc

    if claims.get("nonce") != nonce:
        raise GoogleTokenInvalid("Invalid Google identity token.")
    if claims.get("azp") not in (None, client_id):
        raise GoogleTokenInvalid("Invalid Google identity token.")

    subject = claims.get("sub")
    email = claims.get("email")
    email_verified = claims.get("email_verified")
    verified = email_verified is True or email_verified == "true"
    if not isinstance(subject, str) or not subject or len(subject) > 255:
        raise GoogleTokenInvalid("Invalid Google identity token.")
    if not isinstance(email, str) or not verified or "@" not in email:
        raise GoogleTokenInvalid("Invalid Google identity token.")
    normalized = email.strip().lower()
    if not normalized or len(normalized) > 320:
        raise GoogleTokenInvalid("Invalid Google identity token.")

    return GoogleIdentityClaims(subject=subject, email=normalized)
