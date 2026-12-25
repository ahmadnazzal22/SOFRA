import os, sys, time, uuid
sys.path.insert(0, os.getcwd())
os.environ.setdefault("SOFRA_TESTING", "1")
from types import SimpleNamespace
from fastapi import FastAPI
from pydantic_ai import capture_run_messages
from app.services.assistant_provider import configure_assistant_model_adapter
from app.services.assistant_runtime import AssistantModelContext
app = FastAPI()
configure_assistant_model_adapter(app)
adapter = app.state.assistant_model_adapter
print("provider", adapter.provider_name, adapter.model_name, flush=True)
t0 = time.perf_counter()
with capture_run_messages() as messages:
    turn = adapter.complete(
        [{"role": "user", "content": "بدي شاورما دجاج بأقل من ٥ دينار"}],
        [],
        context=AssistantModelContext(session=None, user=SimpleNamespace(id=uuid.uuid4(), global_role=None), trace_id="token-probe"),
    )
print("latency_s", round(time.perf_counter() - t0, 1), flush=True)
for m in messages:
    usage = getattr(m, "usage", None)
    print("msg", type(m).__name__, "usage", usage, flush=True)
print("tools", turn.tools_used, flush=True)
print("text", turn.text[:200], flush=True)
