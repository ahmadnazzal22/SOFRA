import os, sys, json
sys.path.insert(0, "C:/dev/SOFRA/backend")
os.environ.setdefault("SOFRA_ENVIRONMENT", "test")
os.environ.setdefault("TEST_DATABASE_URL", "postgresql+psycopg://sofra_test_user:SuperSecretTempPass123!@127.0.0.1:5432/sofra_test?options=-csearch_path%3Dsofra_core%2Cpublic")
os.environ.setdefault("SOFRA_ENABLE_TEST_CATALOG", "1")
os.environ.setdefault("SOFRA_TESTING", "1")

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from app.services.assistant_runtime import run_assistant_turn
from app.models.identity import User

class FakeAdapter:
    def complete(self, messages, tools):
        return {"text": "أكيد في عنا حلويات كتير! شو بتحب تختار؟", "tool_calls": []}

engine = create_engine(os.environ["TEST_DATABASE_URL"], pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)
session = SessionLocal()
try:
    row = session.execute(text("select id, email, role_id, status from sofra_core.users where email='customer.sofra.test@gmail.com' limit 1")).mappings().first()
    if not row:
        row = session.execute(text("select id, email, role_id, status from sofra_core.users limit 1")).mappings().first()
    print("user row:", dict(row) if row else None)
    if not row:
        print("NO USER"); sys.exit(1)
    user = session.get(User, row["id"])
    print("user obj:", getattr(user,'email',None), "role:", getattr(getattr(user,'role',None),'key',None), "global_role:", getattr(getattr(user,'global_role',None),'key',None))
    resp = run_assistant_turn(session, user, "شو عندكم من حلويات؟", adapter=FakeAdapter(), history=[], trace_id="trace-sweets-2")
    print("ANSWER_SOURCE:", resp.answer_source)
    print("TOOLS_USED:", resp.tools_used)
    print("ANSWER:")
    print(resp.answer[:800])
except Exception as e:
    import traceback
    traceback.print_exc()
finally:
    session.close()
