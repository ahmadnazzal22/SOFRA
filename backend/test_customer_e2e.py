import json
import urllib.request
import urllib.error
import sys

BASE = "http://127.0.0.1:8000"
PHONE = "+962790000002"
PASSWORD = "SecurePass12345!"


def request(path, body=None, method="POST", extra_headers=None):
    data = json.dumps(body).encode() if body else None
    headers = {"Content-Type": "application/json"}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(
        f"{BASE}{path}",
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


# Step 1: Register
status, body = request("/auth/register", {
    "phone": PHONE,
    "password": PASSWORD,
    "name": "Test Customer",
})
print(f"1. Register: {status} {body}")
if status != 202:
    sys.exit(1)

# Step 2: Get OTP via test endpoint
status, body = request("/auth/test/otp", {
    "phone": PHONE,
}, extra_headers={"X-Test-API-Key": "test-api-key-123"})
print(f"2. Test OTP: {status} {body}")
if status != 200 or "code" not in body:
    sys.exit(1)

code = body["code"]
print(f"   OTP: {code}")

# Step 3: Verify phone
status, body = request("/auth/verify-phone", {
    "phone": PHONE,
    "code": code,
})
print(f"3. Verify phone: {status} {body}")
if status != 200:
    sys.exit(1)

# Step 4: Login
status, body = request("/auth/login", {
    "phone": PHONE,
    "password": PASSWORD,
})
print(f"4. Login: {status} {list(body.keys()) if isinstance(body, dict) else body}")
if status != 200:
    sys.exit(1)

access_token = body.get("access_token")
print(f"   Token: {access_token[:50]}...")

# Step 5: Get me
status, body = request("/auth/me", method="GET", extra_headers={"Authorization": f"Bearer {access_token}"})
print(f"5. Get me: {status} {json.dumps(body, indent=2)[:300]}")
if status == 200:
    print("SUCCESS: Customer E2E flow complete")
else:
    print("FAILED")
