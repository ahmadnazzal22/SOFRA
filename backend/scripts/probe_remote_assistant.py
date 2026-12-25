"""Probe a real remote OpenAI-compatible assistant provider.

Run this only against a provider you have verified is free for your use.  It
sends one Arabic customer-style question plus public test-catalog tool output
(no personal data, tokens or credentials) and prints measured latency, the
tools the model actually called and the grounded answer.

Example (anonymous free tier, no key):

    TEST_DATABASE_URL=... SOFRA_TESTING=1 \
    SOFRA_ASSISTANT_PROVIDER=openai-compatible \
    SOFRA_ASSISTANT_FREE_ONLY=true \
    SOFRA_ASSISTANT_ANONYMOUS_FREE=true \
    SOFRA_ASSISTANT_MODEL=openai-fast \
    SOFRA_ASSISTANT_BASE_URL=https://text.pollinations.ai/openai \
    python scripts/probe_remote_assistant.py --message "بدي برغر"
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db.session import create_test_database_engine  # noqa: E402
from app.services.assistant_provider import (  # noqa: E402
    configure_assistant_model_adapter,
)
from app.services.assistant_runtime import AssistantModelContext  # noqa: E402

_ARABIC = re.compile(r"[\u0600-\u06FF]")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--message", default="بدي برغر، شو عندكم؟")
    parser.add_argument("--runs", type=int, default=1)
    args = parser.parse_args()

    app = FastAPI()
    configure_assistant_model_adapter(app)
    adapter = getattr(app.state, "assistant_model_adapter", None)
    if adapter is None:
        print("No assistant provider configured.", file=sys.stderr)
        return 2

    engine = create_test_database_engine()
    results = []
    try:
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT current_database()")) == "sofra_test"
            session = Session(bind=connection)
            assert session.scalar(text("SELECT current_database()")) == "sofra_test"
            customer = SimpleNamespace(id=uuid.uuid4(), global_role=None)
            for index in range(args.runs):
                context = AssistantModelContext(
                    session=session,
                    user=customer,
                    trace_id=f"remote-probe-{uuid.uuid4().hex[:8]}",
                )
                started = time.perf_counter()
                try:
                    turn = adapter.complete(
                        [{"role": "user", "content": args.message}],
                        [],
                        context=context,
                    )
                except Exception as error:  # report, never mask
                    elapsed_ms = round((time.perf_counter() - started) * 1000)
                    results.append(
                        {
                            "run": index + 1,
                            "ok": False,
                            "latency_ms": elapsed_ms,
                            "error_type": type(error).__name__,
                            "error": str(error)[:300],
                        }
                    )
                    continue
                elapsed_ms = round((time.perf_counter() - started) * 1000)
                results.append(
                    {
                        "run": index + 1,
                        "ok": bool(turn.text.strip()),
                        "latency_ms": elapsed_ms,
                        "tools_used": turn.tools_used,
                        "blocks": len(turn.blocks),
                        "arabic": bool(_ARABIC.search(turn.text)),
                        "answer": turn.text[:600],
                    }
                )
    finally:
        engine.dispose()

    payload = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "provider": getattr(adapter, "provider_name", None),
        "model": getattr(adapter, "model_name", None),
        "base_url_source": os.getenv("SOFRA_ASSISTANT_BASE_URL", ""),
        "message": args.message,
        "results": results,
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0 if all(item["ok"] for item in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
