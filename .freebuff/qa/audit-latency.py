import os, sys, time, statistics
sys.path.insert(0, "C:/dev/SOFRA/backend")
os.environ.setdefault("SOFRA_OLLAMA_MODEL", "qwen2.5:1.5b")

CASES = [
    "بدي شاورما دجاج لشخصين بأقل من 5",
    "اقترح مطعماً قريباً",
    "وين طلبي؟",
    "hello, a burger for two under 10 JOD",
    "شورما لحم(أكتبها بالعامية)",
]

def p95(vals):
    if not vals: return None
    s = sorted(vals)
    idx = max(0, int(round(0.95 * len(s))) - 1)
    return s[min(idx, len(s)-1)]

def main():
    try:
        from app.services.assistant_runtime import run_assistant_turn
    except Exception as e:
        print("IMPORT_FAIL run_assistant_turn:", e)
        return
    print("run_assistant_turn imported OK")
    # Direct-call path needs a session/user; if signature mismatch, report it honestly.
    import inspect
    print("signature:", inspect.signature(run_assistant_turn))
    # Measure tool layer only if easy: catalog search via HTTP on running 8002.
    import urllib.request, urllib.parse, json
    times = []
    for i in range(5):
        t0 = time.time()
        try:
            q = urllib.parse.urlencode({"q": "شاورما", "limit": 5})
            with urllib.request.urlopen(f"http://127.0.0.1:8002/catalog/search?{q}", timeout=20) as r:
                body = r.read()
            dt = time.time() - t0
            times.append(dt)
            print(f"catalog/search #{i+1}: {dt:.3f}s bytes={len(body)}")
        except Exception as e:
            print(f"catalog/search #{i+1}: ERROR {e} after {time.time()-t0:.3f}s")
    if times:
        print(f"catalog mean={statistics.mean(times):.3f}s p95={p95(times):.3f}s min={min(times):.3f} max={max(times):.3f}")
    print("NOTE: full chat latency NOT measured here (needs auth session). See pytest durations in audit-bot.log.")

if __name__ == "__main__":
    main()
