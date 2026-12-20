"""One assistant turn with a fresh login, written to probe_one.json."""

from __future__ import annotations

import json
import os
import sys
import time

import httpx

BASE = "http://127.0.0.1:8001"
MESSAGE = sys.argv[1] if len(sys.argv) > 1 else "بدي بيتزا مارغريتا"

with httpx.Client(base_url=BASE, timeout=600) as client:
    login = client.post(
        "/auth/login",
        json={
            "phone": "+962790000001",
            "password": os.environ.get("SOFRA_TEST_PASSWORD", ""),
        },
    )
    login.raise_for_status()
    token = login.json()["access_token"]
    started = time.time()
    response = client.post(
        "/assistant/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": MESSAGE},
    )
    record = {
        "message": MESSAGE,
        "status": response.status_code,
        "seconds": round(time.time() - started, 1),
        "body": response.json(),
    }
    with open("probe_one.json", "w", encoding="utf-8") as handle:
        json.dump(record, handle, ensure_ascii=False, indent=2)
    print(record["status"], record["seconds"], "s")
