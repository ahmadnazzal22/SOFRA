"""Ask the configured Ollama model what it would call for one message."""

from __future__ import annotations

import json
import sys

from app.services.assistant_runtime import _SYSTEM_PROMPT
from app.services.assistant_tools import tool_catalog
from app.services.ollama_assistant_adapter import OllamaModelAdapter

MODEL = "qwen2.5:3b-instruct-q4_K_M"
MESSAGE = sys.argv[1] if len(sys.argv) > 1 else "بدي بيتزا مارغريتا"

adapter = OllamaModelAdapter(model=MODEL)
tools = [
    tool
    for tool in tool_catalog()
    if tool["name"] in {"search_catalog", "search_restaurants", "track_order"}
]
turn = adapter.complete(
    [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": MESSAGE},
    ],
    tools,
)
print(
    json.dumps(
        {
            "message": MESSAGE,
            "text": turn.text,
            "tool_calls": [call.model_dump() for call in turn.tool_calls],
        },
        ensure_ascii=False,
        indent=1,
    )
)
