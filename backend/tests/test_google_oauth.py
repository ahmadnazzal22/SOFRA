"""Google OpenID Connect tests: signature/claim verification and the full flow.

No live Google credentials are involved. A local loopback server stands in for
Google's token and JWKS endpoints and signs tokens with a real RSA key, so the
signature path, the JWKS fetch, the claim checks and the account-linking rules
are all exercised for real. The endpoint override is only possible because the
suite runs with ``SOFRA_ENVIRONMENT=test``; a separate test proves that the same
override is refused everywhere else.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Generator
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from sqlalchemy import select
from sqlalchemy.orm import Session

pytest.importorskip("httpx", reason="OAuth HTTP tests need httpx for TestClient")

from fastapi.testclient import TestClient

from app.core.auth_settings import AuthSettings
from app.models.identity import Role, User
from app.models.oauth import OAuthIdentity
from app.services import google_oauth
from app.services.google_oauth import (
    GoogleAccountUnavailable,
    GoogleOAuthError,
    GoogleOAuthNotConfigured,
    GoogleOAuthSettings,
    build_authorization_url,
    create_link_ticket,
    link_identity,
    read_link_ticket,
    verify_google_id_token,
)
from tests.test_http_auth import HttpAuthEnvironment, _auth, http_env  # noqa: F401

CLIENT_ID = "sofra-test-client.apps.googleusercontent.com"
CLIENT_SECRET = "test-client-secret"
REDIRECT_URI = "http://127.0.0.1:3000/api/auth/google/callback"
PASSWORD = "correct-horse-battery-staple"


def _b64url(value: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _unique_phone() -> str:
    return f"+9627{uuid.uuid4().int % 10**9:09d}"


@pytest.fixture(scope="module")
def signing_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def key_id() -> str:
    return "test-key-1"


@pytest.fixture(scope="module")
def fake_google(
    signing_key: rsa.RSAPrivateKey, key_id: str
) -> Generator[dict[str, Any], None, None]:
    """A loopback stand-in for Google's token and JWKS endpoints."""
    numbers = signing_key.public_key().public_numbers()
    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": key_id,
        "n": _b64url(numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")),
        "e": _b64url(numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")),
    }
    state: dict[str, Any] = {"id_token": "", "status": 200, "form": {}}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:  # keep the test output clean
            return

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            if urlsplit(self.path).path != "/jwks":
                self.send_error(404)
                return
            body = json.dumps({"keys": [jwk]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            if urlsplit(self.path).path != "/token":
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length).decode("utf-8")
            state["form"] = {k: v[0] for k, v in parse_qs(raw).items()}
            body = json.dumps({"id_token": state["id_token"]}).encode()
            self.send_response(state["status"])
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    state.update({"base": base, "jwks_url": f"{base}/jwks", "token_url": f"{base}/token"})
    try:
        yield state
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def oauth_env(
    monkeypatch: pytest.MonkeyPatch, fake_google: dict[str, Any]
) -> GoogleOAuthSettings:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", REDIRECT_URI)
    monkeypatch.setenv("GOOGLE_OAUTH_TOKEN_ENDPOINT", fake_google["token_url"])
    monkeypatch.setenv("GOOGLE_OAUTH_JWKS_URL", fake_google["jwks_url"])
    monkeypatch.setenv("GOOGLE_OAUTH_ISSUER", fake_google["base"])
    return GoogleOAuthSettings.from_environment()


def _claims(**overrides: Any) -> dict[str, Any]:
    now = int(datetime.now(timezone.utc).timestamp())
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "google-subject-1",
        "email": "Customer@Example.com",
        "email_verified": True,
        "iat": now - 30,
        "exp": now + 600,
        "nonce": "nonce-value-1234567890",
    }
    claims.update(overrides)
    return claims


def _sign(
    claims: dict[str, Any],
    key: rsa.RSAPrivateKey,
    kid: str,
    *,
    alg: str = "RS256",
) -> str:
    header = {"alg": alg, "kid": kid, "typ": "JWT"}
    header_part = _b64url(json.dumps(header).encode())
    claims_part = _b64url(json.dumps(claims).encode())
    signature = key.sign(
        f"{header_part}.{claims_part}".encode("ascii"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    return f"{header_part}.{claims_part}.{_b64url(signature)}"


# --------------------------------------------------------------------- unit
def test_authorization_url_carries_pkce_nonce_and_state(
    oauth_env: GoogleOAuthSettings,
) -> None:
    url = build_authorization_url(
        oauth_env,
        state="state-1",
        nonce="nonce-1",
        code_challenge="challenge-1",
    )
    query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert query["client_id"] == CLIENT_ID
    assert query["redirect_uri"] == REDIRECT_URI
    assert query["response_type"] == "code"
    assert query["state"] == "state-1"
    assert query["nonce"] == "nonce-1"
    assert query["code_challenge"] == "challenge-1"
    assert query["code_challenge_method"] == "S256"
    assert "openid" in query["scope"]


def test_valid_id_token_is_accepted(
    oauth_env: GoogleOAuthSettings, signing_key: rsa.RSAPrivateKey, key_id: str
) -> None:
    token = _sign(_claims(), signing_key, key_id)
    identity = verify_google_id_token(
        token, oauth_env, nonce="nonce-value-1234567890"
    )
    assert identity.subject == "google-subject-1"
    assert identity.email == "customer@example.com"
    assert identity.email_verified is True


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "someone-else.apps.googleusercontent.com"},
        {"iss": "https://evil.example"},
        {"exp": 1000},
        {"nonce": "another-nonce-0000000"},
        {"email_verified": False},
        {"email": None},
        {"sub": ""},
        {"iat": 4102444800},
    ],
)
def test_id_token_claim_rejections(
    oauth_env: GoogleOAuthSettings,
    signing_key: rsa.RSAPrivateKey,
    key_id: str,
    overrides: dict[str, Any],
) -> None:
    token = _sign(_claims(**overrides), signing_key, key_id)
    with pytest.raises(GoogleOAuthError):
        verify_google_id_token(token, oauth_env, nonce="nonce-value-1234567890")


def test_id_token_rejects_hs256_and_unsigned_alg(
    oauth_env: GoogleOAuthSettings, signing_key: rsa.RSAPrivateKey, key_id: str
) -> None:
    import base64
    import hashlib
    import hmac

    header = _b64url(json.dumps({"alg": "HS256", "kid": key_id}).encode())
    claims_part = _b64url(json.dumps(_claims()).encode())
    signature = hmac.new(
        CLIENT_SECRET.encode(), f"{header}.{claims_part}".encode(), hashlib.sha256
    ).digest()
    with pytest.raises(GoogleOAuthError):
        verify_google_id_token(
            f"{header}.{claims_part}.{_b64url(signature)}",
            oauth_env,
            nonce="nonce-value-1234567890",
        )

    none_header = _b64url(json.dumps({"alg": "none", "kid": key_id}).encode())
    none_token = f"{none_header}.{claims_part}."
    with pytest.raises(GoogleOAuthError):
        verify_google_id_token(
            none_token, oauth_env, nonce="nonce-value-1234567890"
        )
    assert base64.urlsafe_b64decode  # silence unused import in strict linters


def test_id_token_rejects_tampered_claims(
    oauth_env: GoogleOAuthSettings, signing_key: rsa.RSAPrivateKey, key_id: str
) -> None:
    token = _sign(_claims(), signing_key, key_id)
    header_part, _, signature_part = token.split(".")
    tampered = _b64url(json.dumps(_claims(email="attacker@example.com")).encode())
    with pytest.raises(GoogleOAuthError):
        verify_google_id_token(
            f"{header_part}.{tampered}.{signature_part}",
            oauth_env,
            nonce="nonce-value-1234567890",
        )


def test_id_token_rejects_unknown_key_id(
    oauth_env: GoogleOAuthSettings, signing_key: rsa.RSAPrivateKey
) -> None:
    token = _sign(_claims(), signing_key, "rotated-away-key")
    with pytest.raises(GoogleOAuthError):
        verify_google_id_token(token, oauth_env, nonce="nonce-value-1234567890")


def test_endpoint_override_is_refused_outside_the_test_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SOFRA_ENVIRONMENT", raising=False)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", REDIRECT_URI)
    monkeypatch.setenv("GOOGLE_OAUTH_JWKS_URL", "http://127.0.0.1:9999/jwks")
    with pytest.raises(GoogleOAuthNotConfigured):
        GoogleOAuthSettings.from_environment()


def test_endpoint_override_must_be_loopback_in_the_test_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SOFRA_ENVIRONMENT", "test")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("GOOGLE_REDIRECT_URI", REDIRECT_URI)
    monkeypatch.setenv("GOOGLE_OAUTH_JWKS_URL", "https://evil.example/jwks")
    with pytest.raises(GoogleOAuthNotConfigured):
        GoogleOAuthSettings.from_environment()


def test_missing_client_configuration_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in (
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REDIRECT_URI",
        "GOOGLE_OAUTH_JWKS_URL",
        "GOOGLE_OAUTH_TOKEN_ENDPOINT",
        "GOOGLE_OAUTH_ISSUER",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(GoogleOAuthNotConfigured):
        GoogleOAuthSettings.from_environment()


def test_link_ticket_roundtrip_expiry_and_tampering(
    oauth_env: GoogleOAuthSettings, auth_settings: AuthSettings
) -> None:
    identity = google_oauth.GoogleIdentity(
        subject="google-subject-9", email="a@example.com", email_verified=True
    )
    ticket = create_link_ticket(identity, auth_settings)
    assert read_link_ticket(ticket, auth_settings).subject == "google-subject-9"
    with pytest.raises(GoogleOAuthError):
        read_link_ticket(f"{ticket}x", auth_settings)
    with pytest.raises(GoogleOAuthError):
        read_link_ticket(ticket, auth_settings, now=10**12)


# ------------------------------------------------------------------ database
def _verified_user(env: HttpAuthEnvironment, role_key: str = "customer") -> User:
    phone = env.create_verified_user(role_key=role_key)
    with env.session() as db:
        return db.scalar(select(User).where(User.phone_e164 == phone))


def _identity(subject: str = "google-subject-db") -> google_oauth.GoogleIdentity:
    return google_oauth.GoogleIdentity(
        subject=subject, email="db@example.com", email_verified=True
    )


def test_identity_cannot_be_linked_to_two_users(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
) -> None:
    env, _ = http_env
    first = _verified_user(env)
    second = _verified_user(env)
    with env.session() as db:
        user = db.get(User, first.id)
        link_identity(db, user=user, identity=_identity())
        db.commit()
    with env.session() as db:
        other = db.get(User, second.id)
        with pytest.raises(GoogleAccountUnavailable):
            link_identity(db, user=other, identity=_identity())


def test_user_cannot_link_a_second_google_identity(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
) -> None:
    env, _ = http_env
    user_id = _verified_user(env).id
    with env.session() as db:
        user = db.get(User, user_id)
        link_identity(db, user=user, identity=_identity("subject-a"))
        db.commit()
    with env.session() as db:
        user = db.get(User, user_id)
        with pytest.raises(GoogleAccountUnavailable):
            link_identity(db, user=user, identity=_identity("subject-b"))


def test_exchange_returns_link_ticket_for_unknown_identity(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
    auth_settings: AuthSettings,
    fake_google: dict[str, Any],
    signing_key: rsa.RSAPrivateKey,
    key_id: str,
) -> None:
    _, client = http_env
    fake_google["status"] = 200
    fake_google["id_token"] = _sign(_claims(), signing_key, key_id)
    response = client.post(
        "/auth/google/exchange",
        json={
            "code": "auth-code-unknown",
            "code_verifier": "v" * 64,
            "redirect_uri": REDIRECT_URI,
            "nonce": "nonce-value-1234567890",
            "state": "state-1",
        },
    )
    assert response.status_code == 409
    payload = response.json()
    assert payload["code"] == "google_account_not_linked"
    assert read_link_ticket(payload["link_ticket"], auth_settings).subject == "google-subject-1"
    # The provider was called with the PKCE verifier and the client secret.
    assert fake_google["form"]["grant_type"] == "authorization_code"
    assert fake_google["form"]["code_verifier"] == "v" * 64
    assert fake_google["form"]["client_id"] == CLIENT_ID


def test_full_google_signup_link_and_signin_flow(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
    auth_settings: AuthSettings,
    fake_google: dict[str, Any],
    signing_key: rsa.RSAPrivateKey,
    key_id: str,
) -> None:
    env, client = http_env
    phone = _unique_phone()
    env._phones.append(phone)
    fake_google["status"] = 200
    fake_google["id_token"] = _sign(
        _claims(sub="google-subject-flow", email="flow@example.com"),
        signing_key,
        key_id,
    )
    exchange_body = {
        "code": "auth-code-flow",
        "code_verifier": "v" * 64,
        "redirect_uri": REDIRECT_URI,
        "nonce": "nonce-value-1234567890",
        "state": "state-flow",
    }

    first = client.post("/auth/google/exchange", json=exchange_body)
    assert first.status_code == 409
    ticket = first.json()["link_ticket"]

    registered = client.post(
        "/auth/google/register",
        json={"link_ticket": ticket, "phone": phone, "password": PASSWORD},
    )
    assert registered.status_code == 202
    assert env.whatsapp.deliveries, "registration must dispatch an OTP"
    code = env.whatsapp.deliveries[-1][1]

    # A Google link without a verified phone must not produce a session yet.
    pending = client.post("/auth/google/exchange", json=exchange_body)
    assert pending.status_code == 403
    assert pending.json()["code"] == "google_phone_verification_required"

    verified = client.post("/auth/verify-phone", json={"phone": phone, "code": code})
    assert verified.status_code == 200

    signed_in = client.post("/auth/google/exchange", json=exchange_body)
    assert signed_in.status_code == 200
    tokens = signed_in.json()
    me = client.get("/auth/me", headers=_auth(tokens["access_token"]))
    assert me.status_code == 200
    assert me.json()["phone_e164"] == phone

    # Replaying the same code is not a second identity link.
    with env.session() as db:
        rows = db.scalars(
            select(OAuthIdentity).where(OAuthIdentity.subject == "google-subject-flow")
        ).all()
        assert len(rows) == 1
        assert rows[0].email == "flow@example.com"


def test_exchange_rejects_mismatched_redirect_uri(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
    fake_google: dict[str, Any],
    signing_key: rsa.RSAPrivateKey,
    key_id: str,
) -> None:
    _, client = http_env
    fake_google["status"] = 200
    fake_google["id_token"] = _sign(_claims(), signing_key, key_id)
    response = client.post(
        "/auth/google/exchange",
        json={
            "code": "auth-code-1",
            "code_verifier": "v" * 64,
            "redirect_uri": "https://attacker.example/callback",
            "nonce": "nonce-value-1234567890",
        },
    )
    assert response.status_code == 401


def test_exchange_rejects_provider_failure(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
    fake_google: dict[str, Any],
) -> None:
    _, client = http_env
    fake_google["status"] = 400
    fake_google["id_token"] = ""
    response = client.post(
        "/auth/google/exchange",
        json={
            "code": "auth-code-1",
            "code_verifier": "v" * 64,
            "redirect_uri": REDIRECT_URI,
            "nonce": "nonce-value-1234567890",
        },
    )
    assert response.status_code == 401


def test_admin_google_signin_is_refused(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
    fake_google: dict[str, Any],
    signing_key: rsa.RSAPrivateKey,
    key_id: str,
) -> None:
    env, client = http_env
    admin = _verified_user(env, role_key="admin")
    with env.session() as db:
        user = db.get(User, admin.id)
        link_identity(db, user=user, identity=_identity("google-subject-admin"))
        db.commit()
    fake_google["status"] = 200
    fake_google["id_token"] = _sign(
        _claims(sub="google-subject-admin"), signing_key, key_id
    )
    response = client.post(
        "/auth/google/exchange",
        json={
            "code": "auth-code-admin",
            "code_verifier": "v" * 64,
            "redirect_uri": REDIRECT_URI,
            "nonce": "nonce-value-1234567890",
        },
    )
    assert response.status_code == 403
    assert response.json()["code"] == "google_admin_password_required"


def test_link_route_requires_authentication_and_binds_the_session_user(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
    auth_settings: AuthSettings,
) -> None:
    env, client = http_env
    user = _verified_user(env)
    ticket = create_link_ticket(_identity("google-subject-session"), auth_settings)

    anonymous = client.post("/auth/google/link", json={"link_ticket": ticket})
    assert anonymous.status_code == 401

    # Sign in with the phone/password path to obtain a real session.
    login = client.post(
        "/auth/login", json={"phone": user.phone_e164, "password": PASSWORD}
    )
    assert login.status_code == 200
    linked = client.post(
        "/auth/google/link",
        json={"link_ticket": ticket},
        headers=_auth(login.json()["access_token"]),
    )
    assert linked.status_code == 200
    assert linked.json() == {
        "linked": True,
        "provider": "google",
        "email": "db@example.com",
    }
    with env.session() as db:
        row = db.scalar(
            select(OAuthIdentity).where(
                OAuthIdentity.subject == "google-subject-session"
            )
        )
        assert row is not None and row.user_id == user.id


def test_google_config_reports_disabled_without_credentials(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, client = http_env
    for name in (
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REDIRECT_URI",
        "GOOGLE_OAUTH_JWKS_URL",
        "GOOGLE_OAUTH_TOKEN_ENDPOINT",
        "GOOGLE_OAUTH_ISSUER",
    ):
        monkeypatch.delenv(name, raising=False)
    response = client.get("/auth/google/config")
    assert response.status_code == 200
    assert response.json() == {
        "enabled": False,
        "client_id": "",
        "redirect_uri": "",
        "scopes": "",
    }


def test_google_config_never_exposes_the_client_secret(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
) -> None:
    _, client = http_env
    response = client.get("/auth/google/config")
    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert body["client_id"] == CLIENT_ID
    assert CLIENT_SECRET not in response.text


def test_roles_seeded_helper_reports_existing_roles(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
) -> None:
    """Guard: the fixture seeds the roles the OAuth tests depend on."""
    env, _ = http_env
    with env.session() as db:
        keys = {row.key for row in db.scalars(select(Role)).all()}
    assert {"customer", "admin"} <= keys


# --------------------------------------------------------------- Google nonce
from datetime import datetime, timedelta, timezone  # noqa: E402

from app.models.authentication import GoogleNonce  # noqa: E402


def _issue_nonce(client: TestClient) -> str:
    response = client.get("/auth/google/nonce")
    assert response.status_code == 200, f"Nonce issuance failed: {response.text}"
    return response.json()["nonce"]


def test_google_nonce_issuance_returns_valid_nonce(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
) -> None:
    env, client = http_env
    env.ensure_roles("customer")

    response = client.get("/auth/google/nonce")
    assert response.status_code == 200
    body = response.json()
    assert "nonce" in body
    assert isinstance(body["nonce"], str)
    assert len(body["nonce"]) >= 32


def test_google_nonce_issuance_rejects_when_not_configured(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
) -> None:
    env, client = http_env
    env.ensure_roles("customer")

    from app.api.deps import get_auth_settings
    from app.main import app

    previous = app.dependency_overrides.get(get_auth_settings)
    app.dependency_overrides[get_auth_settings] = lambda: replace(
        env.settings, google_client_id=None
    )
    try:
        response = client.get("/auth/google/nonce")
        assert response.status_code == 503
        assert response.json()["detail"] == "Google sign-in is not configured."
    finally:
        if previous is None:
            app.dependency_overrides.pop(get_auth_settings, None)
        else:
            app.dependency_overrides[get_auth_settings] = previous


def test_google_login_with_server_issued_nonce_succeeds(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
    auth_settings: AuthSettings,
    fake_google: dict[str, Any],
    signing_key: rsa.RSAPrivateKey,
    key_id: str,
) -> None:
    env, client = http_env
    env.ensure_roles("customer")
    phone = env.create_verified_user()
    with env.session() as db:
        user = db.scalar(select(User).where(User.phone_e164 == phone))
        user.email = "customer@example.com"
        db.commit()
    nonce = _issue_nonce(client)
    fake_google["status"] = 200
    fake_google["id_token"] = _sign(
        _claims(
            email="customer@example.com",
            nonce=nonce,
            iss=fake_google["base"],
            azp="sofra-test-client.apps.googleusercontent.com",
        ),
        signing_key, key_id,
    )

    response = client.post(
        "/auth/google", json={"id_token": fake_google["id_token"], "nonce": nonce}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"] and body["refresh_token"]


def test_google_login_rejects_unknown_nonce(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
) -> None:
    env, client = http_env
    env.ensure_roles("customer")

    response = client.post(
        "/auth/google",
        json={"id_token": "x" * 200, "nonce": "never-issued-nonce-0123456789abcdef"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Google sign-in failed."


def test_google_login_rejects_expired_nonce(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
) -> None:
    env, client = http_env
    env.ensure_roles("customer")

    now = datetime.now(timezone.utc)
    with env.session() as db:
        expired = GoogleNonce(
            nonce="expired-nonce-0123456789abcdef0123456789abcdef",
            expires_at=now - timedelta(minutes=5),
            created_at=now - timedelta(minutes=10),
        )
        db.add(expired)
        db.flush()

    response = client.post(
        "/auth/google",
        json={"id_token": "x" * 200, "nonce": "expired-nonce-0123456789abcdef0123456789abcdef"},
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Google sign-in failed."


def test_google_login_rejects_replayed_nonce(
    http_env: tuple[HttpAuthEnvironment, TestClient],  # noqa: F811
    oauth_env: GoogleOAuthSettings,
    auth_settings: AuthSettings,
    fake_google: dict[str, Any],
    signing_key: rsa.RSAPrivateKey,
    key_id: str,
) -> None:
    env, client = http_env
    env.ensure_roles("customer")
    phone = env.create_verified_user()
    with env.session() as db:
        user = db.scalar(select(User).where(User.phone_e164 == phone))
        user.email = "customer@example.com"
        db.commit()
    nonce = _issue_nonce(client)
    fake_google["status"] = 200
    fake_google["id_token"] = _sign(
        _claims(
            email="customer@example.com",
            nonce=nonce,
            iss=fake_google["base"],
            azp="sofra-test-client.apps.googleusercontent.com",
        ),
        signing_key, key_id,
    )

    response1 = client.post(
        "/auth/google", json={"id_token": fake_google["id_token"], "nonce": nonce}
    )
    assert response1.status_code == 200

    response2 = client.post(
        "/auth/google", json={"id_token": fake_google["id_token"], "nonce": nonce}
    )
    assert response2.status_code == 401
    assert response2.json()["detail"] == "Google sign-in failed."
