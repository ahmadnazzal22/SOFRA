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


# Login
status, body = req("/auth/courier/login", {"username": "sofra.test.courier", "password": "CorrectHorseBatteryStaple12"})
if status != 200:
    print(f"Login failed: {status} {body}")
    sys.exit(1)
token = body["access_token"]
auth = {"Authorization": f"Bearer {token}"}
print("Logged in as courier")

# Set availability to online
status, body = req("/courier/availability", {"status": "online"}, method="PUT", headers=auth)
print(f"Set availability online: {status} {json.dumps(body)[:200]}")

# Get offers
status, body = req("/courier/offers", method="GET", headers=auth)
print(f"Offers: {status} count={len(body) if isinstance(body, list) else 'n/a'}")
if isinstance(body, list) and body:
    offer = body[0]
    print(f"First offer: id={offer['id']} status={offer['status']} order={offer['order_id']}")
    
    # Accept offer
    status2, body2 = req(f"/courier/offers/{offer['id']}/accept", {}, method="POST", headers=auth)
    print(f"Accept offer: {status2} {json.dumps(body2)[:300]}")

# COD due
status3, body3 = req("/courier/cod/due", method="GET", headers=auth)
print(f"COD due: {status3} count={len(body3) if isinstance(body3, list) else 'n/a'}")

# Settlements
status4, body4 = req("/courier/settlements", method="GET", headers=auth)
print(f"Settlements: {status4} count={len(body4) if isinstance(body4, list) else 'n/a'}")

print("DONE")
