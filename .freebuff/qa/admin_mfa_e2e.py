"""Admin MFA end-to-end check on sofra_test.

Fixture step (same as the project's backend tests): create a dedicated test
admin and seed its TOTP credential with the application's own MFA services.
Verification step: the real HTTP flow -- password login -> MFA challenge ->
TOTP verify -> access token -> protected admin route.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+psycopg://sofra_test_user:local-dev-only-not-a-secret"
    "@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic",
)
os.environ.setdefault("SOFRA_ENVIRONMENT", "test")
if not os.environ.get("AUTH_MFA_ENCRYPTION_KEY"):
    raise SystemExit("Set AUTH_MFA_ENCRYPTION_KEY (for example from the git-ignored .env.mfa.local).")
os.environ.setdefault("AUTH_JWT_SIGNING_SECRET", "jjjjjjjjjjjjjjjjjjjjjjjjjjjjjjjj")
os.environ.setdefault("AUTH_OTP_HMAC_SECRET", "oooooooooooooooooooooooooooooooo")

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.models.authentication import AdminMfaCredential  # noqa: E402
from app.models.identity import Role, User  # noqa: E402
from app.services.mfa import encrypt_totp_secret, generate_totp_secret, totp_code  # noqa: E402
from app.services.password import hash_password  # noqa: E402

BASE = "http://127.0.0.1:8002"
PHONE = os.environ.get("ADMIN_PHONE", "+962790000150")
PASSWORD = os.environ.get("ADMIN_PASSWORD", "AdminMfaE2E!2026")
KEY = base64.urlsafe_b64decode(os.environ["AUTH_MFA_ENCRYPTION_KEY"] + "==")


def http(method: str, path: str, body: dict | None = None, token: str | None = None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method)
    request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        raw = error.read() or b"{}"
        try:
            return error.code, json.loads(raw)
        except ValueError:
            return error.code, {"raw": raw[:200].decode("utf-8", "replace")}


def seed_fixture() -> str:
    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with Session(engine) as session, session.begin():
            role = session.scalar(select(Role).where(Role.key == "admin"))
            assert role is not None, "admin role missing"
            user = session.scalar(select(User).where(User.phone_e164 == PHONE))
            if user is None:
                user = User(
                    phone_e164=PHONE,
                    password_hash=hash_password(PASSWORD),
                    role_id=role.id,
                    status="active",
                    phone_verified_at=datetime.now(timezone.utc),
                    full_name="MFA Test Admin",
                )
                session.add(user)
                session.flush()
            else:
                user.password_hash = hash_password(PASSWORD)
                user.role_id = role.id
                user.status = "active"
                user.phone_verified_at = user.phone_verified_at or datetime.now(timezone.utc)
            credential = session.scalar(
                select(AdminMfaCredential).where(AdminMfaCredential.user_id == user.id)
            )
            if credential is None:
                secret = generate_totp_secret()
                session.add(
                    AdminMfaCredential(
                        user_id=user.id,
                        encrypted_secret=encrypt_totp_secret(secret, KEY),
                    )
                )
            else:
                secret = _read_secret(credential.encrypted_secret)
            session.flush()
            return secret
    finally:
        engine.dispose()


def _read_secret(encrypted: bytes) -> str:
    from app.services.mfa import decrypt_totp_secret

    return decrypt_totp_secret(encrypted, KEY)


def main() -> int:
    secret = seed_fixture()
    print("STEP fixture: admin", PHONE, "with enrolled TOTP credential")

    status, body = http("POST", "/auth/login", {"phone": PHONE, "password": PASSWORD})
    print("STEP login:", status, json.dumps(body)[:120])
    if status != 200 or "challenge_token" not in body:
        print("FAIL: expected an MFA challenge, got", status)
        return 1
    challenge = body["challenge_token"]

    # A bad code must be rejected (no session leak).
    bad_status, _ = http("POST", "/auth/mfa/verify", {"challenge_token": challenge, "code": "000000"})
    print("STEP bad code:", bad_status)
    if bad_status != 401:
        print("FAIL: bad TOTP was not rejected")
        return 1

    status, body = http("POST", "/auth/login", {"phone": PHONE, "password": PASSWORD})
    if status != 200 or "challenge_token" not in body:
        print("FAIL: second challenge failed", status, json.dumps(body)[:120])
        return 1
    challenge = body["challenge_token"]
    code = totp_code(secret)
    status, tokens = http("POST", "/auth/mfa/verify", {"challenge_token": challenge, "code": code})
    print("STEP verify:", status, "keys=", sorted(tokens.keys()))
    if status != 200 or not tokens.get("access_token"):
        print("FAIL: valid TOTP did not issue a session")
        return 1
    access = tokens["access_token"]
    print("STEP expires_in:", tokens.get("expires_in"))

    # The same challenge token must not be reusable.
    replay, _ = http("POST", "/auth/mfa/verify", {"challenge_token": challenge, "code": code})
    print("STEP challenge replay:", replay)
    if replay == 200:
        print("FAIL: challenge token was reusable")
        return 1

    status, me = http("GET", "/auth/me", token=access)
    print("STEP /auth/me:", status, me.get("phone_e164"), me.get("global_role"))
    if status != 200:
        print("FAIL: admin session is not valid")
        return 1

    status, users = http("GET", "/admin/users?limit=1", token=access)
    print("STEP protected /admin/users:", status, "total=", users.get("total"))
    if status != 200:
        print("FAIL: protected admin route rejected a valid MFA session")
        return 1

    status, _ = http("POST", "/auth/logout", {"refresh_token": tokens.get("refresh_token", "")}, token=access)
    print("STEP logout:", status)
    status, after = http("GET", "/admin/users?limit=1", token=access)
    print("STEP protected route after logout:", status)
    print("PASS: admin MFA login -> challenge -> TOTP -> session -> protected route")
    return 0


if __name__ == "__main__":
    sys.exit(main())
