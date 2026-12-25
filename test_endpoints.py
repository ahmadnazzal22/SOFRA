import urllib.request

# Test /health endpoint
try:
    r = urllib.request.urlopen("http://127.0.0.1:8003/health")
    print(f"/health: {r.status} - {r.read().decode()[:100]}")
except Exception as e:
    print(f"/health: ERROR - {e}")

# Test /api/health endpoint
try:
    r = urllib.request.urlopen("http://127.0.0.1:8003/api/health")
    print(f"/api/health: {r.status} - {r.read().decode()[:100]}")
except Exception as e:
    print(f"/api/health: ERROR - {e}")

# Test /ready endpoint
try:
    r = urllib.request.urlopen("http://127.0.0.1:8003/ready")
    print(f"/ready: {r.status} - {r.read().decode()[:100]}")
except Exception as e:
    print(f"/ready: ERROR - {e}")