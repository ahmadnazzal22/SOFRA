import urllib.request, json

data = json.dumps({"username": "962790000101", "password": "TestAdminPass12345!"}).encode()
req = urllib.request.Request(
    "http://127.0.0.1:8002/auth/admin/login",
    data=data,
    headers={"Content-Type": "application/json"},
)
try:
    resp = urllib.request.urlopen(req, timeout=10)
    print("STATUS:", resp.status)
    print("BODY:", resp.read().decode()[:500])
except urllib.error.HTTPError as e:
    print("STATUS:", e.code)
    print("BODY:", e.read().decode()[:500])
except Exception as e:
    print("ERROR:", e)