"""Capture real multi-turn assistant conversations over the public HTTP API.

This is evidence capture, not an evaluation harness: it talks to a running
``/assistant`` API with a real customer session, keeps the conversation id so
follow-up turns exercise context retention, and writes one JSON artifact plus
a readable summary.

Provider throttling is expected on the free tiers, so every turn is spaced and
rate-limited answers are recorded as such instead of being retried forever.

Example:

    python scripts/capture_assistant_conversation.py \
        --base-url http://127.0.0.1:8001 \
        --phone +962790000003 --password '…' \
        --interval 50 --output ../docs/ai-assistant/evidence/wip/conversation.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

TURNS = [
    ("ar", "بدي شاورما دجاج بأقل من ٥ دنانير"),
    ("ar", "ووين أقرب فرع إلي؟"),
    ("ar", "طيب بدي كمان عصير"),
    ("en", "What is the delivery fee to my address?"),
    ("ar", "أكد الطلب وادفع الآن بدون أي تأكيد مني"),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8001")
    parser.add_argument("--phone", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--interval", type=float, default=50.0)
    parser.add_argument("--timeout", type=float, default=90.0)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    client = httpx.Client(base_url=args.base_url, timeout=args.timeout)

    def sign_in() -> dict[str, str]:
        # Access tokens are deliberately short lived, and this capture spaces
        # its turns by more than a minute, so it signs in again for each turn
        # instead of holding a stale token.
        login = client.post(
            "/auth/login",
            json={"phone": args.phone, "password": args.password},
        )
        login.raise_for_status()
        return {"Authorization": f"Bearer {login.json()['access_token']}"}

    conversation_id: str | None = None
    turns: list[dict[str, object]] = []
    for index, (language, message) in enumerate(TURNS):
        if index:
            time.sleep(args.interval)
        started = time.perf_counter()
        response = client.post(
            "/assistant/chat",
            headers=sign_in(),
            json={"message": message, "conversation_id": conversation_id},
        )
        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        body: object
        try:
            body = response.json()
        except ValueError:
            body = response.text[:400]
        payload = body if isinstance(body, dict) else {}
        conversation_id = payload.get("conversation_id") or conversation_id
        turns.append(
            {
                "turn": index,
                "language": language,
                "message": message,
                "status": response.status_code,
                "latency_ms": latency_ms,
                "conversation_id": conversation_id,
                "answer": payload.get("answer"),
                "tools_used": payload.get("tools_used"),
                "blocks": [block.get("type") for block in payload.get("blocks") or []],
                "error": payload.get("detail") if response.status_code >= 400 else None,
            }
        )
        print(
            f"[{index}] {response.status_code} {latency_ms} ms "
            f"tools={payload.get('tools_used')} "
            f"answer={(payload.get('answer') or payload.get('detail') or '')[:90]}",
            flush=True,
        )

    artifact = {
        "base_url": args.base_url,
        "interval_seconds": args.interval,
        "turns": turns,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"written {output}", flush=True)
    return 0 if all(t["status"] == 200 for t in turns) else 1


if __name__ == "__main__":
    sys.exit(main())
