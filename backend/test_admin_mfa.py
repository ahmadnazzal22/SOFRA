import json
import urllib.request
import urllib.error
import sys
import time

sys.path.insert(0, "C:/dev/SOFRA/backend")

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models.identity import User
from app.models.authentication import AdminMfaCredential
from app.services.mfa import decrypt_totp_secret, totp_code
from app.core.auth_settings import AuthSettings

BASE = "http://127.0.0.1:8000"
ADMIN_USER = "sofra.test.admin"
ADMIN_PASS = "CorrectHorseBatteryStaple12"


def request(path, body):
    data = json.dumps(body).encode()
    req = urllib.request.Request(
        f"{BASE}{path}",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# Step 1: Get MFA challenge
status, body = request("/auth/admin/login", {
    "username": ADMIN_USER,
    "password": ADMIN_PASS,
})
print(f"1. Admin login: {status} {body}")
if status != 200 or not body.get("requires_mfa"):
    sys.exit(1)

challenge_token = body["challenge_token"]

# Step 2: Generate TOTP code
engine = create_engine("postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test")
SessionLocal = sessionmaker(bind=engine)

with SessionLocal() as db:
    user = db.scalar(select(User).where(User.username == ADMIN_USER))
    cred = db.scalar(
        select(AdminMfaCredential).where(AdminMfaCredential.user_id == user.id)
    )
    assert cred is not None, "MFA credential not found"
    settings = AuthSettings.from_environment()
    secret = decrypt_totp_secret(cred.encrypted_secret, settings.mfa_encryption_key)
    code = totp_code(secret)
print(f"2. TOTP code: {code}")

# Step 3: Verify MFA
status, body = request("/auth/mfa/verify", {
    "challenge_token": challenge_token,
    "code": code,
})
print(f"3. MFA verify: {status} {json.dumps(body, indent=2)[:200]}")
if status == 200:
    print("SUCCESS: Admin MFA verified, tokens issued")
else:
    print("FAILED")
