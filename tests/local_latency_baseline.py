import urllib.request, urllib.parse, json, time, os

BASE = "http://127.0.0.1:8002"
FRONTEND = "http://127.0.0.1:3102"

# Credentials are supplied by the operator; no default account is shipped.
PHONE = os.environ.get("SOFRA_TEST_PHONE")
PASSWORD = os.environ.get("SOFRA_TEST_PASSWORD")
if not PHONE or not PASSWORD:
    raise SystemExit(
        "Set SOFRA_TEST_PHONE and SOFRA_TEST_PASSWORD; no default credentials are shipped."
    )

def time_request(method, url, body=None, token=None, timeout=30):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body or {}).encode() if body else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
            return (time.perf_counter() - start) * 1000, r.status
    except urllib.error.HTTPError as e:
        e.read()
        return (time.perf_counter() - start) * 1000, e.code
    except Exception as e:
        return (time.perf_counter() - start) * 1000, -1, str(e)

def time_bff(method, path, body=None, token=None, timeout=30):
    return time_request(method, f"{FRONTEND}{path}", body, token, timeout)

def time_backend(method, path, body=None, token=None, timeout=30):
    return time_request(method, f"{BASE}{path}", body, token, timeout)

# Login
latency, status = time_backend("POST", "/auth/login", {
    "phone": PHONE,
    "password": PASSWORD
})
print(f"Login: {latency:.1f}ms, status={status}")

token = None
if status == 200:
    try:
        req = urllib.request.Request(f"{BASE}/auth/login",
            data=json.dumps({"phone": PHONE, "password": PASSWORD}).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req) as r:
            resp = json.loads(r.read().decode())
            token = resp.get("access_token")
    except Exception as e:
        print(f"Token error: {e}")

print(f"Token: {token is not None}")
results = {}

print("\n" + "=" * 60)
print("STAGE 1: Health")
print("=" * 60)
latency, status = time_bff("GET", "/api/health")
print(f"BFF health: {latency:.1f}ms, status={status}")
results["bff_health"] = latency
latency, status = time_backend("GET", "/health")
print(f"Backend health: {latency:.1f}ms, status={status}")
results["backend_health"] = latency

print("\n" + "=" * 60)
print("STAGE 2: Catalog Search (burger)")
print("=" * 60)
params = urllib.parse.urlencode({"q": "burger", "browse": "true", "limit": 10})
latency, status = time_bff("GET", f"/api/catalog/search?{params}", token)
print(f"BFF catalog search: {latency:.1f}ms, status={status}")
results["bff_catalog"] = latency
latency, status = time_backend("GET", f"/catalog/search?{params}", token)
print(f"Backend catalog search: {latency:.1f}ms, status={status}")
results["backend_catalog"] = latency

print("\n" + "=" * 60)
print("STAGE 3: Assistant Chat")
print("=" * 60)
for msg in ["مرحبا", "بدي برجر", "بدي شاورما", "وجبة بأقل من 5", "وين طلبي؟"]:
    latency, status = time_bff("POST", "/api/console/assistant/chat", {
        "message": msg,
        "phone": PHONE
    }, token, timeout=60)
    print(f"BFF Assistant '{msg}': {latency:.1f}ms, status={status}")
    results[f"bff_assist_{msg[:3]}"] = latency
    latency, status = time_backend("POST", "/assistant/chat", {
        "message": msg,
        "phone": PHONE
    }, token, timeout=60)
    print(f"Backend Assistant '{msg}': {latency:.1f}ms, status={status}")
    results[f"backend_assist_{msg[:3]}"] = latency

print("\n" + "=" * 60)
print("STAGE 4: Branches")
print("=" * 60)
latency, status = time_bff("GET", "/api/catalog/branches?limit=50", token)
print(f"BFF branches: {latency:.1f}ms, status={status}")
results["bff_branches"] = latency
latency, status = time_backend("GET", "/branches?limit=50", token)
print(f"Backend branches: {latency:.1f}ms, status={status}")
results["backend_branches"] = latency

print("\n" + "=" * 60)
print("SUMMARY - Local Latency Baseline (ms)")
print("=" * 60)
for name, lat in results.items():
    print(f"  {name}: {lat:.1f}ms")

# Calculate BFF overhead
if "bff_catalog" in results and "backend_catalog" in results:
    overhead = results["bff_catalog"] - results["backend_catalog"]
    print(f"\nBFF overhead for catalog search: {overhead:.1f}ms ({(overhead/results['backend_catalog']*100):.0f}% slower)")
if "bff_health" in results and "backend_health" in results:
    overhead = results["bff_health"] - results["backend_health"]
    print(f"BFF overhead for health: {overhead:.1f}ms ({(overhead/results['backend_health']*100):.0f}% slower)")
