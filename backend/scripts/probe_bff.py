import urllib.request

try:
    resp = urllib.request.urlopen("http://127.0.0.1:3102/api/catalog/branches?limit=1", timeout=10)
    print("STATUS:", resp.status)
    print("BODY:", resp.read().decode()[:500])
except urllib.error.HTTPError as e:
    print("STATUS:", e.code)
    print("BODY:", e.read().decode()[:500])
except Exception as e:
    print("ERROR:", e)