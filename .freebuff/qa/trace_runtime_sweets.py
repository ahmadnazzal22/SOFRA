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
        # model replies without tool call
        return {"text": "أكيد في عنا حلويات كتير! شو بتحب تختار؟", "tool_calls": []}

engine = create_engine(os.environ["TEST_DATABASE_URL"], pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine)
session = SessionLocal()
try:
    # get a test user
    row = session.execute(text("select id, email, global_role_id, is_active, is_test_data from sofra_core.users where is_test_data=true limit 1")).mappings().first()
    print("user:", dict(row) if row else None)
    if not row:
        print("NO USER"); sys.exit(1)
    user = session.get(User, row["id"])
    print("user obj:", user.email, user.global_role)
    resp = run_assistant_turn(session, user, "شو عندكم من حلويات؟", adapter=FakeAdapter(), history=[], trace_id="trace-sweets")
    print("ANSWER_SOURCE:", resp.answer_source)
    print("TOOLS_USED:", resp.tools_used)
    print("ANSWER:", resp.answer[:500])
finally:
    session.close()
