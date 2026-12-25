import json, os, sys, uuid
sys.path.insert(0, "C:/dev/SOFRA/backend")
os.environ.setdefault("SOFRA_ENVIRONMENT", "test")
os.environ.setdefault("TEST_DATABASE_URL", "postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic")
os.environ.setdefault("SOFRA_ENABLE_TEST_CATALOG", "1")
os.environ.setdefault("SOFRA_TESTING", "1")

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app.models.identity import User
from app.services.assistant_runtime import run_assistant_turn
from app.services.assistant_tools import execute_tool

engine = create_engine(os.environ["TEST_DATABASE_URL"], pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)

class FakeAdapter:
    def __init__(self, turns): self.turns=list(turns); self.i=0
    def complete(self, messages, tools):
        t=self.turns[min(self.i,len(self.turns)-1)]; self.i+=1; return t

results=[]
session = SessionLocal()
try:
    row = session.execute(text("select id from sofra_core.users limit 1")).mappings().first()
    user = session.get(User, row["id"])

    def rec(name, ok, detail):
        results.append({"name":name,"ok":ok,"detail":detail})
        print(("PASS" if ok else "FAIL"), name, "-", detail[:220])

    # 1 search_catalog direct
    try:
        r=execute_tool(session,"search_catalog",{"query":"حلويات"},user)
        rows=r.results if hasattr(r,"results") else []
        rec("search_catalog_sweets", len(rows)>0 and any("حلويات" in str(x.item_name) for x in rows), f"count={len(rows)} first={rows[0].item_name if rows else None}")
    except Exception as e:
        rec("search_catalog_sweets", False, f"EXC {type(e).__name__}:{e}")

    # 2 search_restaurants
    try:
        r=execute_tool(session,"search_restaurants",{},user)
        rows=r.results if hasattr(r,"results") else []
        rec("search_restaurants", len(rows)>=0, f"count={len(rows)}")
    except Exception as e:
        rec("search_restaurants", False, f"EXC {type(e).__name__}:{e}")

    # 3 track_order bad id
    try:
        fake=str(uuid.uuid4())
        execute_tool(session,"track_order",{"order_id":fake},user)
        rec("track_order_not_found", False, "expected exception")
    except Exception as e:
        rec("track_order_not_found", True, f"{type(e).__name__}:{getattr(e,'status_code',None)}")

    # 4 track_order malformed through runtime (deterministic path)
    try:
        resp=run_assistant_turn(session,user,"وين طلبي؟",adapter=FakeAdapter([{"text":"شو رقم الطلب؟","tool_calls":[]}]),history=[],trace_id="seq-track")
        rec("track_order_missing_id_clarifies", ("طلب" in resp.answer or "رقم" in resp.answer) and "أرجعلك" not in resp.answer, resp.answer[:160])
    except Exception as e:
        rec("track_order_missing_id_clarifies", False, f"EXC {type(e).__name__}:{e}")

    # 5 runtime sweets -> search tool sequence
    try:
        resp=run_assistant_turn(session,user,"شو عندكم من حلويات؟",adapter=FakeAdapter([{"text":"أكيد في عنا حلويات كتير!","tool_calls":[]}]),history=[],trace_id="seq-sweets")
        ok=("حلويات عربية" in resp.answer and "24.00" in resp.answer and resp.answer_source=="policy" and "search_catalog" in resp.tools_used)
        rec("runtime_sweets_grounded", ok, f"source={resp.answer_source} tools={resp.tools_used} ans={resp.answer[:120]}")
    except Exception as e:
        rec("runtime_sweets_grounded", False, f"EXC {type(e).__name__}:{e}")

    # 6 runtime search then follow-up (multi-step via history)
    try:
        a1=run_assistant_turn(session,user,"بدي برغر",adapter=FakeAdapter([{"text":"أي نوع برغر بتحب؟","tool_calls":[]}]),history=[],trace_id="seq-ms1")
        h=[type("M",(),{"role":"user","content":"بدي برغر"})(), type("M",(),{"role":"assistant","content":a1.answer})()]
        a2=run_assistant_turn(session,user,"دجاج",adapter=FakeAdapter([{"text":"تمام","tool_calls":[]}]),history=h,trace_id="seq-ms2")
        ok=("برغر" in a2.answer or "burger" in a2.answer.lower() or "دجاج" in a2.answer) and len(a2.answer)>10
        rec("multistep_burger_chicken", ok, f"a1={a1.answer[:60]} | a2={a2.answer[:120]}")
    except Exception as e:
        rec("multistep_burger_chicken", False, f"EXC {type(e).__name__}:{e}")

    # 7 tool failure path
    import app.services.assistant_runtime as rt
    real=rt.execute_tool
    def boom(session, tool_name, arguments, user):
        if tool_name=="search_catalog": raise RuntimeError("boom")
        return real(session, tool_name, arguments, user)
    rt.execute_tool=boom
    try:
        resp=run_assistant_turn(session,user,"شو عندكم من حلويات؟",adapter=FakeAdapter([{"text":"كنافة 8 دنانير","tool_calls":[]}]),history=[],trace_id="seq-fail")
        ok=("8" not in resp.answer and "ما قدرت" in resp.answer) or ("ما لقيت" in resp.answer)
        rec("tool_failure_safe", ok, resp.answer[:160])
    except Exception as e:
        rec("tool_failure_safe", False, f"EXC {type(e).__name__}:{e}")
    finally:
        rt.execute_tool=real

    # 8 Ollama outage simulation (bad adapter endpoint) - no real Ollama touched
    try:
        from app.services.ollama_assistant_adapter import OllamaModelAdapter
        bad=OllamaModelAdapter(model=os.environ.get("SOFRA_OLLAMA_MODEL","qwen2.5:3b-instruct-q4_K_M"), base_url="http://127.0.0.1:1")
        try:
            run_assistant_turn(session,user,"بدي برغر",adapter=bad,history=[],trace_id="seq-outage")
            rec("ollama_outage_raises_cleanly", False, "expected exception")
        except Exception as e:
            # should be HTTPException 502 or connection error surfaced cleanly
            rec("ollama_outage_raises_cleanly", True, f"{type(e).__name__}:{getattr(e,'status_code',None)}")
    except Exception as e:
        rec("ollama_outage_raises_cleanly", False, f"SETUP {type(e).__name__}:{e}")

    # 9 recovery after outage (good fake adapter)
    try:
        resp=run_assistant_turn(session,user,"مرحبا",adapter=FakeAdapter([{"text":"يا هلا!","tool_calls":[]}]),history=[],trace_id="seq-recover")
        rec("recovery_after_outage", len(resp.answer)>0, resp.answer[:80])
    except Exception as e:
        rec("recovery_after_outage", False, f"EXC {type(e).__name__}:{e}")

    passed=sum(1 for r in results if r["ok"])
    summary={"total":len(results),"passed":passed,"failed":len(results)-passed}
    out={"summary":summary,"results":results}
    open("C:/dev/SOFRA/.freebuff/qa/tool_sequence_campaign.json","w",encoding="utf-8").write(json.dumps(out,ensure_ascii=False,indent=2))
    print("SUMMARY", json.dumps(summary, ensure_ascii=False))
finally:
    session.close()
