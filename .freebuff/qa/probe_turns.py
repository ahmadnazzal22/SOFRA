import json, time, uuid
from types import SimpleNamespace
from app.db.session import get_session_factory
from app.services.assistant_provider import load_assistant_provider_config
from app.services.ollama_assistant_adapter import OllamaModelAdapter
from app.services.assistant_runtime import run_assistant_turn

cfg = load_assistant_provider_config()
adapter = OllamaModelAdapter(
    model=cfg.text_model,
    base_url=str(cfg.options["ollama_base_url"]),
    timeout_seconds=180,
)
user = SimpleNamespace(id=uuid.uuid4(), global_role=SimpleNamespace(key="customer"))
factory = get_session_factory()
prompts = ["بدي شاورما دجاج", "شو عندكم من حلويات؟"]
for prompt in prompts:
    session = factory()
    started = time.perf_counter()
    try:
        reply = run_assistant_turn(session, user, prompt, adapter)
        elapsed = time.perf_counter() - started
        print(json.dumps({
            "prompt": prompt,
            "seconds": round(elapsed, 2),
            "provider": reply.provider,
            "tools": reply.tools_used,
            "answer": reply.answer,
        }, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({
            "prompt": prompt,
            "seconds": round(time.perf_counter() - started, 2),
            "error": f"{type(error).__name__}: {error}",
        }, ensure_ascii=False))
    finally:
        session.close()
