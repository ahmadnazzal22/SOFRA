"""Google OpenID Connect sign-in for SOFRA.

The flow is authorization-code + PKCE, server-side only:

1. the Next BFF creates ``state``, ``nonce`` and a PKCE verifier, keeps them in
   HttpOnly cookies and redirects the browser to Google;
2. Google redirects back to the BFF with ``code`` and ``state``;
3. the BFF posts ``code``/``code_verifier``/``nonce`` here; this module exchanges
   the code with the secret, verifies the returned ``id_token`` and only then
   links or signs in an account.

Security decisions, all fail-closed:

* ``id_token`` signature is verified with Google's published RS256 JWKS (never
  ``alg: none``, never HS256 with the client secret).
* ``iss``, ``aud``, ``exp``, ``iat``/``nbf`` and ``nonce`` are all checked, and
  the nonce comparison is constant-time.
* An unverified email or a missing subject is rejected.
* ``sub`` — never the email — is the identity key.
* An unknown subject gets *no* account: these accounts are phone-first, so a new
  user must complete phone registration. The exchange then returns a signed,
  short-lived link ticket instead of a session.
* Admin accounts are refused: Google sign-in must never bypass administrative
  MFA.
* The token/JWKS endpoints can be overridden **only** in the test environment
  and **only** to a loopback HTTP origin, so production is always pinned to
  Google's hosts.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.models.identity import User
from app.models.oauth import OAuthIdentity
from app.services.audit import record_event
from app.services.auth import TokenPair
from app.services.sessions import create_session_and_refresh
from app.services.tokens import create_access_token

PROVIDER = "google"
GOOGLE_AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUER = "https://accounts.google.com"
# Google has historically presented the bare host as ``iss``; both are official.
_GOOGLE_ISSUERS = ("https://accounts.google.com", "accounts.google.com")
_SCOPES = "openid email profile"
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
_JWKS_TTL_SECONDS = 300
_JWKS_CACHE: dict[str, tuple[float, dict]] = {}
_LINK_TICKET_CONTEXT = "sofra.google.link.v1"
LINK_TICKET_TTL_SECONDS = 600


class GoogleOAuthError(ValueError):
    """The provider response could not be trusted."""


class GoogleOAuthNotConfigured(RuntimeError):
    pass


class GoogleAccountUnavailable(ValueError):
    """A verified Google identity that may not be used for a session.

    ``reason`` is a stable code the route turns into a generic client message:
    ``admin_requires_password_mfa``, ``account_inactive``, ``already_linked``.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class GoogleAccountNotLinked(ValueError):
    """No SOFRA user owns this Google subject yet; a link ticket is issued."""


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str
    email: str
    email_verified: bool
    name: str = ""
    picture: str = ""


@dataclass(frozen=True)
class GoogleOAuthSettings:
    client_id: str
    client_secret: str
    redirect_uri: str
    issuer: str = GOOGLE_ISSUER
    authorization_endpoint: str = GOOGLE_AUTHORIZATION_ENDPOINT
    token_endpoint: str = GOOGLE_TOKEN_ENDPOINT
    jwks_url: str = GOOGLE_JWKS_URL
    scopes: str = _SCOPES

    @classmethod
    def from_environment(cls) -> GoogleOAuthSettings:
        client_id = (os.getenv("GOOGLE_CLIENT_ID") or "").strip()
        client_secret = (os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
        redirect_uri = (os.getenv("GOOGLE_REDIRECT_URI") or "").strip()
        if not client_id or not client_secret or not redirect_uri:
            raise GoogleOAuthNotConfigured(
                "Google sign-in requires GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET "
                "and GOOGLE_REDIRECT_URI."
            )
        settings = cls(
            client_id=client_id,
            client_secret=client_secret,
            redirect_uri=redirect_uri,
            issuer=_pinned_endpoint("GOOGLE_OAUTH_ISSUER", GOOGLE_ISSUER)
            or GOOGLE_ISSUER,
            authorization_endpoint=_pinned_endpoint(
                "GOOGLE_OAUTH_AUTHORIZATION_ENDPOINT", GOOGLE_AUTHORIZATION_ENDPOINT
            )
            or GOOGLE_AUTHORIZATION_ENDPOINT,
            token_endpoint=_pinned_endpoint(
                "GOOGLE_OAUTH_TOKEN_ENDPOINT", GOOGLE_TOKEN_ENDPOINT
            )
            or GOOGLE_TOKEN_ENDPOINT,
            jwks_url=_pinned_endpoint("GOOGLE_OAUTH_JWKS_URL", GOOGLE_JWKS_URL)
            or GOOGLE_JWKS_URL,
        )
        parsed = urlsplit(settings.redirect_uri)
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:
            raise GoogleOAuthNotConfigured(
                "GOOGLE_REDIRECT_URI must be an absolute http(s) URL."
            )
        return settings


def _pinned_endpoint(name: str, default: str) -> str:
    """Return a test-only loopback override, else the pinned Google endpoint.

    There is deliberately no general-purpose override: in every environment
    other than ``test`` a set override is a configuration error, not a redirect
    of trust. In ``test`` the value must be plain HTTP on a loopback host, which
    a remote attacker cannot supply through the public network.
    """
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    if (os.getenv("SOFRA_ENVIRONMENT") or "").strip().lower() != "test":
        raise GoogleOAuthNotConfigured(
            f"{name} may only be overridden in the test environment."
        )
    parsed = urlsplit(raw)
    if parsed.scheme != "http" or (parsed.hostname or "") not in _LOOPBACK_HOSTS:
        raise GoogleOAuthNotConfigured(
            f"{name} must be a loopback HTTP URL in the test environment."
        )
    if parsed.username or parsed.password or parsed.fragment:
        raise GoogleOAuthNotConfigured(f"{name} must be a plain loopback URL.")
    return raw


def build_authorization_url(
    settings: GoogleOAuthSettings,
    *,
    state: str,
    nonce: str,
    code_challenge: str,
) -> str:
    if not state or not nonce or not code_challenge:
        raise GoogleOAuthError("state, nonce and code_challenge are required.")
    query = urlencode(
        {
            "client_id": settings.client_id,
            "redirect_uri": settings.redirect_uri,
            "response_type": "code",
            "scope": settings.scopes,
            "state": state,
            "nonce": nonce,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "online",
            "prompt": "select_account",
        }
    )
    return f"{settings.authorization_endpoint}?{query}"


def _b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _jwks(url: str) -> dict:
    cached = _JWKS_CACHE.get(url)
    now = time.time()
    if cached is not None and now - cached[0] < _JWKS_TTL_SECONDS:
        return cached[1]
    try:
        response = httpx.get(url, timeout=5.0)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise GoogleOAuthError("Google signing keys are unavailable.") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
        raise GoogleOAuthError("Google signing keys are malformed.")
    _JWKS_CACHE[url] = (now, payload)
    return payload


def _rsa_public_key(jwk: dict) -> rsa.RSAPublicKey:
    modulus = jwk.get("n")
    exponent = jwk.get("e")
    if not isinstance(modulus, str) or not isinstance(exponent, str):
        raise GoogleOAuthError("Google signing key is incomplete.")
    public_numbers = rsa.RSAPublicNumbers(
        int.from_bytes(_b64url_decode(exponent), "big"),
        int.from_bytes(_b64url_decode(modulus), "big"),
    )
    return public_numbers.public_key()


def verify_google_id_token(
    id_token: str,
    settings: GoogleOAuthSettings,
    *,
    nonce: str,
    now: int | None = None,
) -> GoogleIdentity:
    """Verify signature and claims of one Google ``id_token``."""
    if not id_token or len(id_token) > 8192:
        raise GoogleOAuthError("The identity token is unusable.")
    parts = id_token.split(".")
    if len(parts) != 3:
        raise GoogleOAuthError("The identity token is malformed.")
    header_part, claims_part, signature_part = parts
    try:
        header = json.loads(_b64url_decode(header_part))
        claims = json.loads(_b64url_decode(claims_part))
        signature = _b64url_decode(signature_part)
    except (ValueError, json.JSONDecodeError) as exc:
        raise GoogleOAuthError("The identity token is malformed.") from exc
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise GoogleOAuthError("The identity token is malformed.")
    if header.get("alg") != "RS256":
        raise GoogleOAuthError("The identity token uses an unsupported algorithm.")
    kid = header.get("kid")
    if not isinstance(kid, str) or not kid:
        raise GoogleOAuthError("The identity token is missing its key id.")

    keys = _jwks(settings.jwks_url).get("keys", [])
    jwk = next(
        (
            item
            for item in keys
            if isinstance(item, dict)
            and item.get("kid") == kid
            and item.get("kty") == "RSA"
            and item.get("use", "sig") == "sig"
        ),
        None,
    )
    if jwk is None:
        # A rotation can race the cache: drop it and retry exactly once.
        _JWKS_CACHE.pop(settings.jwks_url, None)
        keys = _jwks(settings.jwks_url).get("keys", [])
        jwk = next(
            (
                item
                for item in keys
                if isinstance(item, dict)
                and item.get("kid") == kid
                and item.get("kty") == "RSA"
            ),
            None,
        )
    if jwk is None:
        raise GoogleOAuthError("The identity token was signed by an unknown key.")
    try:
        _rsa_public_key(jwk).verify(
            signature,
            f"{header_part}.{claims_part}".encode("ascii"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except InvalidSignature as exc:
        raise GoogleOAuthError("The identity token signature is invalid.") from exc
    except (ValueError, TypeError) as exc:
        raise GoogleOAuthError("The identity token is malformed.") from exc

    instant = int(time.time()) if now is None else now
    issuer = claims.get("iss")
    accepted_issuers = {settings.issuer, *_GOOGLE_ISSUERS}
    if not isinstance(issuer, str) or issuer not in accepted_issuers:
        raise GoogleOAuthError("The identity token issuer is not Google.")
    audience = claims.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if settings.client_id not in [
        item for item in audiences if isinstance(item, str)
    ]:
        raise GoogleOAuthError("The identity token was issued for another client.")
    expires_at = claims.get("exp")
    issued_at = claims.get("iat")
    not_before = claims.get("nbf")
    if type(expires_at) is not int or expires_at <= instant:
        raise GoogleOAuthError("The identity token has expired.")
    if type(issued_at) is not int or issued_at > instant + 120:
        raise GoogleOAuthError("The identity token was issued in the future.")
    if not_before is not None and (type(not_before) is not int or not_before > instant):
        raise GoogleOAuthError("The identity token is not valid yet.")
    token_nonce = claims.get("nonce")
    if not isinstance(token_nonce, str) or not hmac.compare_digest(
        token_nonce, nonce
    ):
        raise GoogleOAuthError("The identity token nonce does not match.")

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.strip():
        raise GoogleOAuthError("The identity token has no subject.")
    email = claims.get("email")
    verified = claims.get("email_verified")
    verified_bool = verified is True or str(verified).lower() == "true"
    if not isinstance(email, str) or "@" not in email or not verified_bool:
        raise GoogleOAuthError("The Google account has no verified email address.")
    name = claims.get("name") if isinstance(claims.get("name"), str) else ""
    picture = claims.get("picture") if isinstance(claims.get("picture"), str) else ""
    return GoogleIdentity(
        subject=subject,
        email=email.strip().lower(),
        email_verified=True,
        name=name or "",
        picture=picture or "",
    )


def exchange_code_for_identity(
    settings: GoogleOAuthSettings,
    *,
    code: str,
    code_verifier: str,
    redirect_uri: str,
    nonce: str,
) -> GoogleIdentity:
    """Exchange an authorization code and return the verified identity."""
    if not code or len(code) > 2048:
        raise GoogleOAuthError("The authorization code is unusable.")
    if len(code_verifier) < 43 or len(code_verifier) > 128:
        raise GoogleOAuthError("The PKCE verifier is unusable.")
    if redirect_uri != settings.redirect_uri:
        raise GoogleOAuthError("The redirect URI does not match this client.")
    try:
        response = httpx.post(
            settings.token_endpoint,
            data={
                "code": code,
                "client_id": settings.client_id,
                "client_secret": settings.client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise GoogleOAuthError("Google could not be reached.") from exc
    if response.status_code != 200:
        # The provider body can echo request parameters; never surface it.
        raise GoogleOAuthError("Google rejected the authorization code.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise GoogleOAuthError("Google returned an unreadable answer.") from exc
    id_token = payload.get("id_token") if isinstance(payload, dict) else None
    if not isinstance(id_token, str):
        raise GoogleOAuthError("Google did not return an identity token.")
    return verify_google_id_token(id_token, settings, nonce=nonce)


def create_link_ticket(
    identity: GoogleIdentity,
    settings: AuthSettings,
    *,
    now: int | None = None,
) -> str:
    instant = int(time.time()) if now is None else now
    payload = {
        "ctx": _LINK_TICKET_CONTEXT,
        "provider": PROVIDER,
        "sub": identity.subject,
        "email": identity.email,
        "iat": instant,
        "exp": instant + LINK_TICKET_TTL_SECONDS,
    }
    body = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode()
    ).rstrip(b"=")
    signature = hmac.new(
        settings.jwt_signing_secret,
        _LINK_TICKET_CONTEXT.encode("ascii") + b"." + body,
        hashlib.sha256,
    ).digest()
    return f"{body.decode('ascii')}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode('ascii')}"


def read_link_ticket(
    ticket: str, settings: AuthSettings, *, now: int | None = None
) -> GoogleIdentity:
    if not ticket or len(ticket) > 4096 or "." not in ticket:
        raise GoogleOAuthError("The link ticket is unusable.")
    body_part, signature_part = ticket.split(".", 1)
    try:
        body = body_part.encode("ascii")
        signature = _b64url_decode(signature_part)
    except (ValueError, UnicodeEncodeError) as exc:
        raise GoogleOAuthError("The link ticket is unusable.") from exc
    expected = hmac.new(
        settings.jwt_signing_secret,
        _LINK_TICKET_CONTEXT.encode("ascii") + b"." + body,
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(expected, signature):
        raise GoogleOAuthError("The link ticket signature is invalid.")
    try:
        payload = json.loads(_b64url_decode(body_part))
    except (ValueError, json.JSONDecodeError) as exc:
        raise GoogleOAuthError("The link ticket is unusable.") from exc
    instant = int(time.time()) if now is None else now
    if (
        not isinstance(payload, dict)
        or payload.get("ctx") != _LINK_TICKET_CONTEXT
        or payload.get("provider") != PROVIDER
        or type(payload.get("exp")) is not int
        or payload["exp"] <= instant
    ):
        raise GoogleOAuthError("The link ticket has expired.")
    subject = payload.get("sub")
    email = payload.get("email")
    if not isinstance(subject, str) or not isinstance(email, str):
        raise GoogleOAuthError("The link ticket is unusable.")
    return GoogleIdentity(subject=subject, email=email, email_verified=True)


def identity_for_subject(session: Session, subject: str) -> OAuthIdentity | None:
    return session.scalar(
        select(OAuthIdentity).where(
            OAuthIdentity.provider == PROVIDER,
            OAuthIdentity.subject == subject,
        )
    )


def link_identity(
    session: Session, *, user: User, identity: GoogleIdentity
) -> OAuthIdentity:
    """Bind a verified Google subject to ``user``, refusing silent rebinding."""
    existing = identity_for_subject(session, identity.subject)
    if existing is not None:
        if existing.user_id != user.id:
            raise GoogleAccountUnavailable("already_linked")
        existing.email = identity.email
        existing.email_verified = True
        return existing
    owned = session.scalar(
        select(OAuthIdentity).where(
            OAuthIdentity.user_id == user.id,
            OAuthIdentity.provider == PROVIDER,
        )
    )
    if owned is not None:
        # One Google account per user: replacing it silently would let a second
        # Google identity take over login for an existing account.
        raise GoogleAccountUnavailable("already_linked")
    row = OAuthIdentity(
        user_id=user.id,
        provider=PROVIDER,
        subject=identity.subject,
        email=identity.email,
        email_verified=True,
    )
    session.add(row)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise GoogleAccountUnavailable("already_linked") from exc
    record_event(
        session,
        "auth.oauth.linked",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={"provider": PROVIDER, "identity_id": str(row.id)},
    )
    return row


def sign_in_with_identity(
    session: Session,
    *,
    identity: GoogleIdentity,
    settings: AuthSettings,
    client_ip: str | None = None,
) -> TokenPair:
    """Issue a session for the user that owns this Google subject."""
    row = identity_for_subject(session, identity.subject)
    if row is None:
        raise GoogleAccountNotLinked(identity.subject)
    user = session.get(User, row.user_id)
    if user is None:
        raise GoogleAccountUnavailable("account_inactive")
    if user.global_role is not None and user.global_role.key == "admin":
        # Administrative MFA is mandatory and password-bound; an OAuth token
        # must never stand in for it.
        record_event(
            session,
            "auth.oauth.login.rejected",
            subject_user_id=user.id,
            details={"provider": PROVIDER, "reason": "admin_requires_password_mfa"},
        )
        session.commit()
        raise GoogleAccountUnavailable("admin_requires_password_mfa")
    if user.status != "active" or user.phone_verified_at is None:
        raise GoogleAccountUnavailable("account_inactive")

    refresh_session, refresh_token = create_session_and_refresh(session, user)
    access_token, expires_at = create_access_token(
        user.id, refresh_session.id, settings
    )
    row.last_login_at = datetime.now(timezone.utc)
    record_event(
        session,
        "auth.login.succeeded",
        actor_user_id=user.id,
        subject_user_id=user.id,
        details={
            "session_id": str(refresh_session.id),
            "method": "google",
            "provider": PROVIDER,
            "ip_hash_present": bool(client_ip),
        },
    )
    return TokenPair(access_token, refresh_token, expires_at, refresh_session.id)
