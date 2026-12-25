import json
import urllib.request
import urllib.error
import sys

BASE = "http://127.0.0.1:8000"


def req(path, body=None, method="POST", headers=None):
    data = json.dumps(body).encode() if body else None
    h = {"Content-Type": "application/json"}
    if headers:
        h.update(headers)
    r = urllib.request.Request(f"{BASE}{path}", data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# Login as admin with MFA
def admin_login():
    status, body = req("/auth/admin/login", {"username": "sofra.test.admin", "password": "CorrectHorseBatteryStaple12"})
    if status != 200 or not body.get("requires_mfa"):
        print(f"Admin login failed: {status} {body}")
        sys.exit(1)
    return body["challenge_token"]


# Get TOTP code
def get_totp():
    sys.path.insert(0, "C:/dev/SOFRA/backend")
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from app.models.identity import User
    from app.models.authentication import AdminMfaCredential
    from app.services.mfa import decrypt_totp_secret, totp_code
    from app.core.auth_settings import AuthSettings

    engine = create_engine("postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test")
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == "sofra.test.admin"))
        cred = db.scalar(select(AdminMfaCredential).where(AdminMfaCredential.user_id == user.id))
        settings = AuthSettings.from_environment()
        secret = decrypt_totp_secret(cred.encrypted_secret, settings.mfa_encryption_key)
        return totp_code(secret)


def admin_login_full():
    challenge = admin_login()
    code = get_totp()
    status, body = req("/auth/mfa/verify", {"challenge_token": challenge, "code": code})
    if status != 200:
        print(f"MFA verify failed: {status} {body}")
        sys.exit(1)
    return body["access_token"]


# Test admin endpoints
token = admin_login_full()
print("Admin logged in with MFA")
auth = {"Authorization": f"Bearer {token}"}

# Test admin users list
status, body = req("/admin/users?limit=10", method="GET", headers=auth)
print(f"Admin users list: {status} count={len(body) if isinstance(body, list) else 'n/a'}")

# Test admin stores list
status, body = req("/admin/stores?limit=10", method="GET", headers=auth)
print(f"Admin stores list: {status} count={len(body) if isinstance(body, list) else 'n/a'}")

# Test admin orders list
status, body = req("/admin/orders?limit=10", method="GET", headers=auth)
print(f"Admin orders list: {status} count={len(body) if isinstance(body, list) else 'n/a'}")

# Test admin branches
status, body = req("/admin/branches?limit=10", method="GET", headers=auth)
print(f"Admin branches list: {status} count={len(body) if isinstance(body, list) else 'n/a'}")

print("DONE")
