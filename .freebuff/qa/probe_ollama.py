import json, time
from app.services.assistant_tools import tool_catalog
from app.services.ollama_assistant_adapter import OllamaModelAdapter
from app.services.assistant_provider import load_assistant_provider_config

cfg = load_assistant_provider_config()
adapter = OllamaModelAdapter(
    model=cfg.text_model,
    base_url=str(cfg.options["ollama_base_url"]),
    timeout_seconds=180,
)
tools = [t for t in tool_catalog() if t["name"] in {"search_catalog", "search_restaurants", "check_delivery", "track_order"}]
system = (
    "You are SOFRA's food-ordering assistant in Jordan. Understand Jordanian "
    "colloquial Arabic, including short and misspelled input. Reply in simple "
    "Jordanian Arabic. Use a tool when the user names a dish, asks about "
    "restaurants or delivery, or asks about an order. Never invent prices or "
    "items. Use at most one emoji and none with money or errors."
)
prompts = ["مرحبا كيفك؟", "بدي شاورما دجاج", "معي ٥ ليرات بدي وجبة", "شو عندكم من حلويات؟"]
for prompt in prompts:
    started = time.perf_counter()
    try:
        turn = adapter.complete(
            [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            tools,
        )
        elapsed = time.perf_counter() - started
        print(json.dumps({
            "prompt": prompt,
            "seconds": round(elapsed, 2),
            "text": turn.text,
            "tools": [{"name": c.name, "arguments": c.arguments} for c in turn.tool_calls],
        }, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({"prompt": prompt, "error": f"{type(error).__name__}: {error}"}, ensure_ascii=False))
