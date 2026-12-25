import urllib.request
import os

# Test /ready endpoint - default
try:
    r = urllib.request.urlopen("http://127.0.0.1:8003/ready")
    print(f"/ready (default): {r.status} - {r.read().decode()[:100]}")
except Exception as e:
    print(f"/ready (default): ERROR - {e}")

# Test with SOFRA_ENVIRONMENT=test
os.environ["SOFRA_ENVIRONMENT"] = "test"
try:
    r = urllib.request.urlopen("http://127.0.0.1:8003/ready")
    print(f"/ready (test env): {r.status} - {r.read().decode()[:100]}")
except Exception as e:
    print(f"/ready (test env): ERROR - {e}")

# Reset
del os.environ["SOFRA_ENVIRONMENT"]