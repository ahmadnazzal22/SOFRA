import json, os, sys, time, statistics, threading
sys.path.insert(0, "C:/dev/SOFRA/backend")
os.environ.setdefault("SOFRA_ENVIRONMENT", "test")
os.environ.setdefault("TEST_DATABASE_URL", "postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic")
os.environ.setdefault("SOFRA_ENABLE_TEST_CATALOG", "1")
os.environ.setdefault("SOFRA_TESTING", "1")
os.environ.setdefault("SOFRA_OLLAMA_MODEL", os.environ.get("SOFRA_OLLAMA_MODEL","qwen2.5:3b-instruct-q4_K_M"))

import psutil
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app.models.identity import User
from app.services.assistant_runtime import run_assistant_turn
from app.services.ollama_assistant_adapter import OllamaModelAdapter

engine = create_engine(os.environ["TEST_DATABASE_URL"], pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)

def get_user(session):
    row = session.execute(text("select id from sofra_core.users limit 1")).mappings().first()
    return session.get(User, row["id"])

class TimedAdapter:
    def __init__(self, inner):
        self.inner = inner
        self.model_ms = []
    def complete(self, messages, tools):
        t0=time.perf_counter()
        r=self.inner.complete(messages, tools)
        self.model_ms.append((time.perf_counter()-t0)*1000)
        return r

# wrap execute_tool by monkeypatch
import app.services.assistant_runtime as rt
real_exec = rt.execute_tool
tool_ms = []
def wrapped_exec(session, tool_name, arguments, user):
    t0=time.perf_counter()
    r=real_exec(session, tool_name, arguments, user)
    tool_ms.append({"tool":tool_name,"ms":(time.perf_counter()-t0)*1000})
    return r
rt.execute_tool = wrapped_exec

adapter = TimedAdapter(OllamaModelAdapter(model=os.environ["SOFRA_OLLAMA_MODEL"]))
messages = [
    "مرحبا",
    "شو عندكم من حلويات؟",
    "بدي شاورما دجاج",
    "كم سعر البرغر؟",
    "وين طلبي؟",
]
# need a real order id? skip track by id; use generic track question handled differently
# also include tool-ish prompts
messages = [
    "مرحبا",
    "شو عندكم من حلويات؟",
    "عندكم كنافة؟",
    "بدي برغر لشخصين",
    "شو أرخص شي عندكم؟",
    "بدي بيتزا",
    "شكرا",
]

proc = psutil.Process(os.getpid())
samples = []
stop=False
def sampler():
    while not stop:
        samples.append({"rss_mb":proc.memory_info().rss/1024/1024, "cpu":psutil.cpu_percent(interval=None)})
        time.sleep(0.5)
th=threading.Thread(target=sampler, daemon=True); th.start()

results=[]
session = SessionLocal()
user = get_user(session)
history=[]
try:
    for msg in messages:
        t0=time.perf_counter()
        tool_ms.clear(); adapter.model_ms.clear()
        err=None; ans=""; src=""; tools=[]
        try:
            resp = run_assistant_turn(session, user, msg, adapter=adapter, history=history[-6:], trace_id=f"perf-{len(results)}")
            ans=resp.answer; src=resp.answer_source; tools=list(resp.tools_used)
            history.append(type("M",(),{"role":"user","content":msg})())
            history.append(type("M",(),{"role":"assistant","content":ans})())
        except Exception as e:
            err=f"{type(e).__name__}:{e}"
            session.rollback()
        total=(time.perf_counter()-t0)*1000
        results.append({"msg":msg,"total_ms":round(total,1),"model_ms": [round(x,1) for x in adapter.model_ms],"tool_ms":tool_ms.copy(),"tools":tools,"source":src,"err":err,"answer_preview":ans[:120]})
        print(json.dumps(results[-1], ensure_ascii=False))
finally:
    stop=True; th.join(timeout=2); session.close()

totals=[r["total_ms"] for r in results if not r["err"]]
model=[m for r in results for m in r["model_ms"]]
tools=[t["ms"] for r in results for t in r["tool_ms"]]
def pct(vals,p):
    if not vals: return None
    s=sorted(vals); k=(len(s)-1)*p/100; f=int(k); c=min(f+1,len(s)-1); return round(s[f]+(s[c]-s[f])*(k-f),1)
summary={"n":len(results),"ok":len(totals),"errors":len(results)-len(totals),
 "total_p50":pct(totals,50),"total_p95":pct(totals,95),"total_max":round(max(totals),1) if totals else None,
 "model_p50":pct(model,50),"model_p95":pct(model,95),"model_max":round(max(model),1) if model else None,
 "tool_p50":pct(tools,50),"tool_p95":pct(tools,95),"tool_max":round(max(tools),1) if tools else None,
 "rss_mb_max":round(max((s["rss_mb"] for s in samples), default=0),1),
 "cpu_samples":len(samples)}
out={"summary":summary,"results":results}
open("C:/dev/SOFRA/.freebuff/qa/conv_perf.json","w",encoding="utf-8").write(json.dumps(out,ensure_ascii=False,indent=2))
print("SUMMARY", json.dumps(summary, ensure_ascii=False))
