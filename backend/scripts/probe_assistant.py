"""End-to-end assistant probe against the local backend and Ollama.

Logs in before every message because access tokens live two minutes while a
local model turn can take longer. Writes UTF-8 results to
``assistant_probe.jsonl`` so Arabic is readable regardless of the console code
page.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8001"
PHONE = "+962790000001"
PASSWORD = os.environ.get("SOFRA_TEST_PASSWORD", "")
if not PASSWORD:
    raise SystemExit("Set SOFRA_TEST_PASSWORD for this probe.")
OUT = Path("assistant_probe.jsonl")

MESSAGES = [
    "بدي بيتزا مارغريتا",
    "بدي بيتزا",
    "بدي شورما",
    "بدي شاورما",
    "بدي برغر",
    "بدي همبرغر",
    "شو عندكم أكل؟",
    "بدي أكل خفيف",
    "بدي أكل مشبع",
    "بدي من مطعم لا كاسا ايطاليانو",
    "بدي صنف سعره معروف",
    "بدي مارغريتا بدون سعر",
    "بدي سوشي",
    "زيد بيتزا مارغريتا على طلبي",
    "وين طلبي؟",
]


def login(client: httpx.Client) -> str:
    response = client.post(
        "/auth/login", json={"phone": PHONE, "password": PASSWORD}
    )
    response.raise_for_status()
    return response.json()["access_token"]


def main() -> int:
    only = sys.argv[1:] or None
    messages = [m for m in MESSAGES if not only or any(o in m for o in only)]
    with httpx.Client(base_url=BASE, timeout=600) as client, OUT.open(
        "w", encoding="utf-8"
    ) as sink:
        for message in messages:
            started = time.time()
            token = login(client)
            try:
                response = client.post(
                    "/assistant/chat",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"message": message},
                )
                body = response.json()
                status = response.status_code
            except Exception as exc:  # noqa: BLE001 - probe
                body = {"error": repr(exc)}
                status = None
            record = {
                "message": message,
                "status": status,
                "seconds": round(time.time() - started, 1),
                "provider": body.get("provider"),
                "tools": body.get("tools_used"),
                "answer": body.get("answer"),
                "detail": body.get("detail"),
                "error": body.get("error"),
            }
            sink.write(json.dumps(record, ensure_ascii=False) + "\n")
            sink.flush()
            print(f"{message} -> {status} {record['seconds']}s {record['tools']}")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
