import json, os, sys, time, urllib.request
sys.path.insert(0, "C:/dev/SOFRA/backend")
os.environ.setdefault("SOFRA_ENVIRONMENT", "test")
os.environ.setdefault("TEST_DATABASE_URL", "postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic")
os.environ.setdefault("SOFRA_ENABLE_TEST_CATALOG", "1")
os.environ.setdefault("SOFRA_TESTING", "1")
MODEL = os.environ.get("SOFRA_OLLAMA_MODEL", "qwen2.5:1.5b")
os.environ["SOFRA_OLLAMA_MODEL"] = MODEL

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app.models.identity import User
import app.services.assistant_runtime as rt
from app.services.assistant_runtime import run_assistant_turn
from app.services.ollama_assistant_adapter import OllamaModelAdapter

engine = create_engine(os.environ["TEST_DATABASE_URL"], pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)

class Timed:
    def __init__(self, inner): self.inner=inner; self.ms=[]
    def complete(self, m, t):
        s=time.perf_counter(); r=self.inner.complete(m,t); self.ms.append((time.perf_counter()-s)*1000); return r

real=rt.execute_tool
def wexec(session,name,args,user):
    s=time.perf_counter(); r=real(session,name,args,user); return r
rt.execute_tool=wexec

# raw TTFT via stream
def ttft():
    payload={"model":MODEL,"messages":[{"role":"user","content":"اكتب جملة قصيرة بالعربية الأردنية عن الشاورما"}],"stream":True,"options":{"num_predict":20}}
    req=urllib.request.Request("http://127.0.0.1:11434/api/chat", data=json.dumps(payload,ensure_ascii=False).encode(), headers={"Content-Type":"application/json"}, method="POST")
    t0=time.perf_counter(); first=None
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            for line in r:
                if line.strip():
                    first=(time.perf_counter()-t0)*1000; break
    except Exception as e:
        return None, str(e)
    total=(time.perf_counter()-t0)*1000
    return round(first,1) if first else None, round(total,1)

messages=[
 "مرحبا",
 "شو عندكم من حلويات؟",
 "بدي برغر لشخصين",
 "شو بتنصحني بوجبة مشبعة بدون فطر؟",
 "بدي اشي يوكل ويشبع لشخصين",
 "قارنلي احسن مطعمين برجر بعمان؟",
 "كم جرعة البنادول؟",
 "شو عندكم كنافة؟",
 "شكرا",
]
adapter=Timed(OllamaModelAdapter(model=MODEL, timeout_seconds=180))
session=SessionLocal()
row=session.execute(text("select id from sofra_core.users limit 1")).mappings().first()
user=session.get(User,row["id"])
history=[]; results=[]
for msg in messages:
    t0=time.perf_counter(); adapter.ms.clear(); err=None; ans=""; src=""; tools=[]
    try:
        resp=run_assistant_turn(session,user,msg,adapter=adapter,history=history[-6:],trace_id="cmp")
        ans=resp.answer; src=resp.answer_source; tools=list(resp.tools_used)
        history.append(type("M",(),{"role":"user","content":msg})()); history.append(type("M",(),{"role":"assistant","content":ans})())
    except Exception as e:
        err=f"{type(e).__name__}"; session.rollback()
    total=(time.perf_counter()-t0)*1000
    invented = bool(rt._MONEY_PATTERN.search(ans)) and not tools
    print(json.dumps({"msg":msg,"ms":round(total,1),"model_ms":[round(x,1) for x in adapter.ms],"tools":tools,"src":src,"err":err,"invented_price":invented,"ans":ans[:100]},ensure_ascii=False),flush=True)
    results.append({"msg":msg,"ms":round(total,1),"err":err,"src":src,"tools":tools,"invented_price":invented})
session.close()
f,t = ttft()
def pct(v,p):
    if not v: return None
    s=sorted(v); k=(len(s)-1)*p/100; fl=int(k); c=min(fl+1,len(s)-1); return round(s[fl]+(s[c]-s[fl])*(k-fl),1)
tot=[r["ms"] for r in results if not r["err"]]
model_ms=[]
# recompute model from print not stored; use totals only + ttft
out={"model":MODEL,"n":len(results),"ok":len(tot),"errors":len(tot)-len(tot),"p50":pct(tot,50),"p95":pct(tot,95),"max":round(max(tot),1) if tot else None,"ttft_ms":f,"stream_total_ms":t,"results":results}
open(f"C:/dev/SOFRA/.freebuff/qa/model_{MODEL.replace(':','_')}.json","w",encoding="utf-8").write(json.dumps(out,ensure_ascii=False,indent=2))
print("SUMMARY",json.dumps(out,ensure_ascii=False),flush=True)
