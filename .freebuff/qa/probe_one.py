import logging, uuid
from types import SimpleNamespace
logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
from app.db.session import get_test_session_factory
from app.services.assistant_provider import load_assistant_provider_config
from app.services.ollama_assistant_adapter import OllamaModelAdapter
from app.services.assistant_runtime import run_assistant_turn
cfg = load_assistant_provider_config()
adapter = OllamaModelAdapter(model=cfg.text_model, base_url=str(cfg.options["ollama_base_url"]), timeout_seconds=180)
user = SimpleNamespace(id=uuid.uuid4(), global_role=SimpleNamespace(key="customer"))
s = get_test_session_factory()()
try:
    r = run_assistant_turn(s, user, "بدي شاورما دجاج", adapter)
    print("OK", r.tools_used, r.answer)
except Exception as e:
    print("ERR", type(e).__name__, e)
finally:
    s.close()
